from datetime import UTC, datetime, timedelta

import httpx
import numpy as np
import pytest
import xarray as xr

from tunatemp import layers
from tunatemp.config import BBox, load_config
from tunatemp.currents import newest_full_hour
from tunatemp.grid import display_grid
from tunatemp.layers import Context
from tunatemp.sources import erddap, ndbc
from tunatemp.util import NoRetry

BBOX = BBox(lon_min=-126.55, lat_min=36.2, lon_max=-121.7, lat_max=40.35)
H0 = 1_796_400_000  # 2026-12-04T16:00Z, on the hour
LAT = np.arange(35.0, 41.5, 0.5, dtype=np.float32)  # 13 values
LON = np.arange(-127.0, -121.0, 0.5, dtype=np.float32)  # 12 values
TIME = (H0 + 3600 * np.arange(10)).astype(np.int32)  # 16Z … 01Z


def _arr(values: np.ndarray, wire: str) -> bytes:
    """XDR array: length twice, then the values (16-bit ints travel as 32-bit)."""
    n = values.size
    return np.array([n, n], ">u4").tobytes() + values.astype(wire).tobytes()


def _decl(typ: str, name: str, a: np.ndarray, dims: tuple[str, ...]) -> str:
    return (
        f"{typ} {name}" + "".join(f"[{d} = {n}]" for d, n in zip(dims, a.shape, strict=True)) + ";"
    )


def dods_axes(time=TIME) -> bytes:
    dds = "\n".join(
        [
            "Dataset {",
            "    " + _decl("Int32", "time", time, ("time",)),
            "    " + _decl("Float32", "lat", LAT, ("lat",)),
            "    " + _decl("Float32", "lon", LON, ("lon",)),
            "} hfradar_uswc_6km;",
        ]
    )
    data = _arr(time, ">i4") + _arr(LAT, ">f4") + _arr(LON, ">f4")
    return dds.encode() + b"\nData:\n" + data


def dods_uv(t: np.ndarray, lat: np.ndarray, lon: np.ndarray, u: np.ndarray, v: np.ndarray) -> bytes:
    lines, data = ["Dataset {"], b""
    for name, a in (("u", u), ("v", v)):
        lines += [
            "    Grid {",
            "     ARRAY:",
            "        " + _decl("Int16", name, a, ("time", "lat", "lon")),
            "     MAPS:",
            "        " + _decl("Int32", "time", t, ("time",)),
            "        " + _decl("Float32", "lat", lat, ("lat",)),
            "        " + _decl("Float32", "lon", lon, ("lon",)),
            f"    }} {name};",
        ]
        data += _arr(a, ">i4") + _arr(t, ">i4") + _arr(lat, ">f4") + _arr(lon, ">f4")
    lines.append("} hfradar_uswc_6km;")
    return "\n".join(lines).encode() + b"\nData:\n" + data


def _sel(query: str) -> list[tuple[int, int]]:
    """The three [a:1:b] ranges of the u projection in a query."""
    import re

    u = query.split(",v")[0]
    return [(int(a), int(b)) for a, b in re.findall(r"\[(\d+):1:(\d+)\]", u)]


def _uv_for(t_idx: tuple[int, int], y: tuple[int, int], x: tuple[int, int], time=TIME) -> bytes:
    t = time[t_idx[0] : t_idx[1] + 1]
    lat, lon = LAT[y[0] : y[1] + 1], LON[x[0] : x[1] + 1]
    shape = (t.size, lat.size, lon.size)
    u = np.full(shape, 25, np.int16)  # 0.25 m/s
    v = np.full(shape, -10, np.int16)  # -0.10 m/s
    u[:, 0, 0] = ndbc.FILL
    return dods_uv(t, lat, lon, u, v)


@pytest.fixture(autouse=True)
def _fresh_hosts():
    erddap.reset_hosts()
    yield
    erddap.reset_hosts()


def test_parse_dods_reads_arrays_in_wire_order():
    got = ndbc.parse_dods(dods_axes())
    assert [n for n, _ in got] == ["time", "lat", "lon"]
    np.testing.assert_array_equal(got[0][1], TIME)
    np.testing.assert_allclose(got[1][1], LAT)
    assert got[0][1].dtype.byteorder in "=|<"  # native, usable by numpy/xarray


def test_parse_dods_grid_gives_array_then_maps_and_int16_comes_as_int32():
    u = np.arange(6, dtype=np.int16).reshape(1, 2, 3) - 3
    body = dods_uv(TIME[:1], LAT[:2], LON[:3], u, u)
    got = ndbc.parse_dods(body)
    assert [n for n, _ in got] == ["u", "time", "lat", "lon", "v", "time", "lat", "lon"]
    np.testing.assert_array_equal(got[0][1], u)


def test_parse_dods_rejects_bad_lengths_and_trailing_bytes():
    body = dods_axes()
    with pytest.raises(ValueError, match="unread bytes"):
        ndbc.parse_dods(body + b"\0\0\0\0")
    bad = body.replace(b"[time = 10]", b"[time = 9]")
    with pytest.raises(ValueError, match="header says 9"):
        ndbc.parse_dods(bad)
    with pytest.raises(ValueError, match="not a DAP2"):
        ndbc.parse_dods(b'Error { code = 3; message = "x"; };')


def test_axis_size_from_error():
    msg = (
        'message = "Invalid Parameter Exception: Bad Projection Request: stop >= size: 2195:2191";'
    )
    assert ndbc.axis_size_from_error(msg) == 2191
    assert ndbc.axis_size_from_error("something else") is None


def test_to_dataset_scales_masks_fill_and_keeps_only_the_window_by_returned_times():
    arrays = ndbc.parse_dods(_uv_for((0, 9), (0, 3), (0, 2)))
    ds = ndbc.to_dataset(arrays, int(TIME[2]), int(TIME[5]))  # (18Z, 21Z]
    assert [str(t)[11:13] for t in ds.time.values] == ["19", "20", "21"]
    assert np.isnan(ds.water_u.values[:, 0, 0]).all()
    np.testing.assert_allclose(ds.water_u.values[:, 1, 1], 0.25)
    np.testing.assert_allclose(ds.water_v.values[:, 1, 1], -0.10)
    assert set(ds.dims) == {"time", "latitude", "longitude"}


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fetch_subsets_bbox_and_window():
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        q = req.url.query.decode()
        seen.append(q)
        if q == "time,lat,lon":
            return httpx.Response(200, content=dods_axes())
        t, y, x = _sel(q)
        return httpx.Response(200, content=_uv_for(t, y, x))

    start = datetime.fromtimestamp(int(TIME[3]), UTC)  # 19Z
    end = datetime.fromtimestamp(int(TIME[7]), UTC)  # 23Z
    ds, newest = ndbc.fetch(BBOX, start, end, _client(handler))
    assert newest == datetime.fromtimestamp(int(TIME[-1]), UTC)
    assert [str(t)[11:13] for t in ds.time.values] == ["20", "21", "22", "23"]
    assert ds.latitude.values.min() >= BBOX.lat_min and ds.latitude.values.max() <= BBOX.lat_max
    assert ds.longitude.values.min() >= BBOX.lon_min and ds.longitude.values.max() <= BBOX.lon_max
    t, _, _ = _sel(seen[1])
    assert t == (0, 9)  # window ± MARGIN_H, clipped to the axis


def test_fetch_backend_with_shorter_axis_clamps_and_uses_returned_times():
    """The axis request hits a backend with 10 hours; the data request one with only 8, whose
    indices are the same hours (same start). The 400 tells us its size; we ask within it."""
    short = TIME[:8]
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        q = req.url.query.decode()
        if q == "time,lat,lon":
            return httpx.Response(200, content=dods_axes())
        t, y, x = _sel(q)
        calls.append(t)
        if t[1] >= short.size:
            stop = f"stop >= size: {t[1] + 1}:{short.size}"
            msg = f'Error {{ code = 3; message = "Bad Projection Request: {stop}"; }};'
            return httpx.Response(400, text=msg)
        return httpx.Response(200, content=_uv_for(t, y, x, short))

    start = datetime.fromtimestamp(int(TIME[5]), UTC)  # 21Z
    end = datetime.fromtimestamp(int(TIME[9]), UTC)  # 01Z
    ds, _ = ndbc.fetch(BBOX, start, end, _client(handler))
    assert calls == [(0, 9), (0, 7)]
    assert [str(t)[11:13] for t in ds.time.values] == ["22", "23"]  # what that backend had


def test_fetch_no_hour_in_window_raises():
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=dods_axes())

    late = datetime.fromtimestamp(int(TIME[-1]) + 7200, UTC)
    with pytest.raises(RuntimeError, match="no hour in"):
        ndbc.fetch(BBOX, late, late + timedelta(hours=1), _client(handler))


def test_newest_full_hour_skips_sparse_newest_hours():
    assert newest_full_hour(np.array([2500, 2600, 2550, 2480, 750]), 0.6) == 3
    assert newest_full_hour(np.array([2500, 2600, 0, 0]), 0.6) == 1
    assert newest_full_hour(np.array([0, 0]), 0.6) == -1
    assert newest_full_hour(np.array([300]), 0.6) == 0


def _ctx() -> Context:
    cfg = load_config()
    return Context(cfg, datetime(2026, 12, 5, 4, tzinfo=UTC), display_grid(cfg), None, attempts=1)


def _hfr_ds() -> xr.Dataset:
    t = np.array(["2026-12-05T01:00"], "datetime64[ns]")
    z = np.zeros((1, 2, 2))
    return xr.Dataset(
        {
            "water_u": (("time", "latitude", "longitude"), z),
            "water_v": (("time", "latitude", "longitude"), z),
        },
        coords={"time": t, "latitude": [37.0, 37.1], "longitude": [-123.0, -122.9]},
    )


def test_hfr_hours_prefers_ndbc(monkeypatch):
    monkeypatch.setattr(ndbc, "fetch", lambda b, s, e: (_hfr_ds(), e))
    monkeypatch.setattr(erddap, "from_servers", lambda *a: pytest.fail("ERDDAP not needed"))
    _, server, _, _ = layers._hfr_hours(_ctx(), 31)
    assert server == ndbc.SERVER


def test_hfr_hours_falls_back_to_erddap(monkeypatch):
    def boom(*a):
        raise RuntimeError("NDBC down")

    monkeypatch.setattr(ndbc, "fetch", boom)
    monkeypatch.setattr(erddap, "from_servers", lambda servers, ds_id, use: ("ds", "erddap", 1, 2))
    assert layers._hfr_hours(_ctx(), 31)[1] == "erddap"


@pytest.mark.parametrize(
    ("ndbc_err", "erddap_err", "expect"),
    [
        (NoRetry("404"), NoRetry("reloading"), NoRetry),  # nothing will recover: don't retry
        (RuntimeError("timeout"), NoRetry("reloading"), RuntimeError),  # NDBC might recover
    ],
)
def test_hfr_hours_reports_both_sources(monkeypatch, ndbc_err, erddap_err, expect):
    def nd(*a):
        raise ndbc_err

    def er(*a):
        raise erddap_err

    monkeypatch.setattr(ndbc, "fetch", nd)
    monkeypatch.setattr(erddap, "from_servers", er)
    with pytest.raises(expect, match="dods.ndbc.noaa.gov") as ei:
        layers._hfr_hours(_ctx(), 31)
    assert isinstance(ei.value, NoRetry) == (expect is NoRetry)


def _hfr_lagging(ctx: Context, lag_h: int):
    """`_hfr_hours` stand-in: hourly uniform currents on a 6×6 grid, newest hour `lag_h` before
    the run, cut to the requested window like the real sources."""

    def fake(c, hours):
        at = np.datetime64(ctx.at.replace(tzinfo=None), "ns")
        t = at - np.arange(60)[::-1] * np.timedelta64(1, "h")
        t = t[(t > at - np.timedelta64(hours, "h")) & (t <= at - np.timedelta64(lag_h, "h"))]
        shape = (t.size, 6, 6)
        ds = xr.Dataset(
            {
                "water_u": (("time", "latitude", "longitude"), np.full(shape, 0.2)),
                "water_v": (("time", "latitude", "longitude"), np.full(shape, 0.1)),
            },
            coords={
                "time": t,
                "latitude": 37.0 + 0.06 * np.arange(6),
                "longitude": -123.0 + 0.06 * np.arange(6),
            },
        )
        return ds, "fake", ctx.at - timedelta(hours=hours), ctx.at

    return fake


def _no_mask(*a):
    raise RuntimeError("no mask in tests")


def test_hf_radar_mean_stays_full_when_the_feed_lags(monkeypatch):
    # 10 h behind (fetching 31 h used to leave 21 of the 25 hours; at 14 h, none passed).
    ctx = _ctx()
    monkeypatch.setattr(layers, "_hfr_hours", _hfr_lagging(ctx, 10))
    monkeypatch.setattr(layers, "open_sea_mask", _no_mask)
    out = {v.name: v.meta for v in layers.hf_radar_currents(ctx)}
    m = out["currents_hfr_25h"]
    assert m["hours_in_window"] == 25 and m["features"] > 0
    assert m["data_time"] == "2026-12-04T18:00:00Z"


def test_hf_radar_stalled_feed_fails_without_retries(monkeypatch):
    from tunatemp.util import NoRetry

    ctx = _ctx()
    monkeypatch.setattr(layers, "_hfr_hours", _hfr_lagging(ctx, 20))
    monkeypatch.setattr(layers, "open_sea_mask", _no_mask)
    with pytest.raises(NoRetry, match=r"stalled: newest hour 2026-12-04T08:00:00Z is 20 h"):
        layers.hf_radar_currents(ctx)
