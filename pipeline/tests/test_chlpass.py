import sys
import types
from datetime import UTC, datetime

import numpy as np
import pytest

from tunatemp import chlpass
from tunatemp.config import load_config
from tunatemp.grid import display_grid
from tunatemp.layers import Context, chl_latest_pass
from tunatemp.publish import LocalStore
from tunatemp.sources import pace
from tunatemp.util import NoRetry


def test_l2_bad_reads_flag_names_including_bit_31():
    meanings = "ATMFAIL LAND CLDICE SPARE HIGHBIT"
    masks = [1, 2, 4, 8, -2147483648]  # int32 in the file: bit 31 is negative
    flags = np.array([0, 1, 2, 4, 8, -2147483648, 4 | 8], dtype=np.int32)
    bad = chlpass.l2_bad(flags, meanings, masks, ["LAND", "CLDICE", "HIGHBIT", "NOTINFILE"])
    assert bad.tolist() == [False, False, True, True, False, True, True]


def swath(n_lines=80, n_px=60, step=0.012, lon0=-124.0, lat0=37.5, skew=0.3):
    """A slanted regular swath (~1.1–1.3 km pixels), like an orbit crossing the region."""
    i, j = np.meshgrid(np.arange(n_lines), np.arange(n_px), indexing="ij")
    lat = lat0 + step * i
    lon = lon0 + step * (j + skew * i) / np.cos(np.deg2rad(lat0))
    return lon, lat


def test_pixel_spacing_matches_the_lattice():
    lon, lat = swath(step=0.01, skew=0.0)
    s = chlpass.pixel_spacing_km(lon, lat)
    assert s.shape == lon.shape
    assert np.allclose(s, 1.11, atol=0.03)  # 0.01° in both directions


def test_swath_to_grid_fills_clear_area_without_holes_and_keeps_cloud_empty():
    lon, lat = swath()
    vals = np.log10(0.2 + 0.01 * np.arange(lon.size).reshape(lon.shape) / lon.size)
    cloud = np.zeros(lon.shape, bool)
    cloud[30:50, 20:40] = True
    vals = np.where(cloud, np.nan, vals)
    spacing = chlpass.pixel_spacing_km(lon, lat)
    glon = np.arange(-126.0, -121.0, 0.01) + 0.005
    glat = np.arange(38.6, 37.2, -0.0086)  # north first, ~1 km rows
    out = chlpass.swath_to_grid(lon, lat, vals, spacing, glon, glat)

    gx, gy = np.meshgrid(glon, glat)

    def nearest_px(x, y):
        d = (lon - x) ** 2 * np.cos(np.deg2rad(37.5)) ** 2 + (lat - y) ** 2
        return np.unravel_index(np.argmin(d), lon.shape)

    # Cells well inside the clear swath all have a value: no holes.
    inner = [(r, c) for r in range(len(glat)) for c in range(len(glon))]
    clear_inner = 0
    for r, c in inner[::7]:
        k = nearest_px(gx[r, c], gy[r, c])
        a, b = k
        near_cloud = cloud[max(a - 2, 0) : a + 3, max(b - 2, 0) : b + 3].any()
        if 2 <= a < 78 and 2 <= b < 58 and not near_cloud:
            clear_inner += 1
            assert np.isfinite(out[r, c])
            assert out[r, c] == pytest.approx(vals[k])
        # Cells nearest a cloud pixel well inside the cloud stay empty.
        if 33 <= a < 47 and 23 <= b < 37:
            assert np.isnan(out[r, c])
    assert clear_inner > 100
    # Nothing far outside the swath.
    assert np.isnan(out[gx < lon.min() - 0.05]).all()


def test_swath_to_grid_all_cloud():
    lon, lat = swath()
    nan = np.full(lon.shape, np.nan)
    out = chlpass.swath_to_grid(
        lon, lat, nan, np.ones(lon.shape), np.array([-124.0]), np.array([37.6])
    )
    assert np.isnan(out).all()


def test_group_passes_splits_orbits_and_days_newest_first():
    t = np.datetime64
    times = [
        t("2026-12-06T20:41:48"),
        t("2026-12-05T20:07:13"),
        t("2026-12-06T20:36:48"),
        t("2026-12-05T21:40:32"),  # next orbit the same day: same overpass
        t("2026-12-05T21:45:32"),
    ]
    assert chlpass.group_passes(times, gap_h=3) == [[2, 0], [1, 3, 4]]
    assert chlpass.group_passes(times, gap_h=1) == [[2, 0], [3, 4], [1]]
    assert chlpass.group_passes([], 3) == []


def test_merge_pass_means_overlaps():
    a = np.array([[0.0, 1.0, np.nan, np.nan]])
    b = np.array([[np.nan, 0.0, 2.0, np.nan]])
    out = chlpass.merge_pass([a, b])
    assert out[0, :3].tolist() == [0.0, 0.5, 2.0]
    assert np.isnan(out[0, 3])


def test_pass_cache_round_trip(tmp_path):
    cfg = load_config()
    grid = display_grid(cfg)
    store = LocalStore(tmp_path)
    cache = pace.PassCache(store, grid, ["CLDICE"], 0.75)
    t1, t2 = np.datetime64("2026-12-06T20:36:48"), np.datetime64("2026-12-01T20:00:00")
    v = np.full(grid.shape, np.nan)
    v[10, 10] = np.log10(0.25)
    seen = np.zeros(grid.shape, bool)
    seen[:20, :30] = True
    cache.put(pace.Granule(t1, v, seen))
    cache.put(pace.Granule(t2, None))
    fresh = pace.PassCache(store, grid, ["CLDICE"], 0.75)
    g = fresh.get(t1)
    assert g is not None and g.log_chl[10, 10] == pytest.approx(np.log10(0.25), abs=1e-3)
    assert np.isnan(g.log_chl[0, 0])
    assert g.viewed is not None and (g.viewed == seen).all()
    empty = fresh.get(t2)
    assert empty is not None and empty.log_chl is None and empty.viewed is None  # nothing seen
    assert fresh.get(np.datetime64("2026-12-07T20:00:00")) is None
    # Another flag list is another cache.
    assert pace.PassCache(store, grid, ["LAND"], 0.75).get(t1) is None
    assert fresh.prune(np.datetime64("2026-12-03T00:00:00")) == 1
    assert pace.PassCache(store, grid, ["CLDICE"], 0.75).get(t2) is None


def fake_pace(monkeypatch, granules: dict):
    """Catalogue = `granules` (start time → log10 chl grid, None, or (chl, viewed)); viewed
    defaults to where chl is finite. Counts downloads."""
    mod = types.ModuleType("earthaccess")
    mod.login = lambda **kw: None
    monkeypatch.setitem(sys.modules, "earthaccess", mod)
    entries = [
        {"umm": {"TemporalExtent": {"RangeDateTime": {"BeginningDateTime": f"{k}Z"}}}}
        for k in granules
    ]
    monkeypatch.setattr(pace, "search", lambda cfg, start, end: entries)
    downloaded: list[str] = []

    def download(todo, grid, flags, frac):
        out = []
        for r in todo:
            t = pace.granule_time(r)
            downloaded.append(str(t))
            g = granules[str(t)]
            chl, viewed = g if isinstance(g, tuple) else (g, None if g is None else np.isfinite(g))
            out.append(pace.Granule(t, chl, viewed))
        return out, []

    monkeypatch.setattr(pace, "download", download)
    return downloaded


def test_latest_pass_skips_cloudy_newer_pass_and_merges_orbits(monkeypatch, tmp_path):
    cfg = load_config()
    grid = display_grid(cfg)
    sea = np.ones(grid.shape, bool)
    west = np.full(grid.shape, np.nan)
    west[:, :200] = np.log10(0.2)
    east = np.full(grid.shape, np.nan)
    east[:, 150:300] = np.log10(0.8)
    speck = np.full(grid.shape, np.nan)
    speck[0, :5] = 0.0  # a few pixels: < 2 % clear
    everywhere = np.ones(grid.shape, bool)
    edge = np.zeros(grid.shape, bool)
    edge[:, -10:] = True  # the swath edge clips the east side: 2 % of the sea viewed
    downloaded = fake_pace(
        monkeypatch,
        {
            "2026-12-05T20:07:13": east,  # older, clearer: not shown
            "2026-12-06T19:32:39": west,  # two orbits of the shown overpass
            "2026-12-06T21:05:57": east,
            "2026-12-07T16:36:48": (speck, everywhere),  # viewed everywhere, cloudy
            "2026-12-07T16:41:48": (None, everywhere),
            "2026-12-07T20:36:48": (None, edge),  # newest: only the swath edge
        },
    )
    at = datetime(2026, 12, 7, 23, tzinfo=UTC)
    ctx = Context(cfg=cfg, at=at, grid=grid, sea=sea, store=LocalStore(tmp_path))
    [layer] = chl_latest_pass(ctx)
    assert layer.name == "chl_pass"
    m = layer.meta
    assert m["data_time"] == "2026-12-06T21:05:57Z" and m["pass_start"] == "2026-12-06T19:32:39Z"
    assert m["granules"] == 2
    assert m["newer_skipped"] == [
        {"time": "2026-12-07T20:36:48Z", "clear_frac": 0.0, "viewed_frac": 0.021},
        {"time": "2026-12-07T16:41:48Z", "clear_frac": 0.0, "viewed_frac": 1.0},
    ]
    assert m["viewed_frac"] == pytest.approx(300 / grid.width, abs=1e-3)
    v = layer.values
    assert v[5, 10] == pytest.approx(0.2)
    assert v[5, 250] == pytest.approx(0.8)
    assert v[5, 175] == pytest.approx(10 ** ((np.log10(0.2) + np.log10(0.8)) / 2))  # overlap
    assert np.isnan(v[5, 400])
    assert m["clear_frac"] == pytest.approx(300 / grid.width, abs=1e-3)
    assert len(downloaded) == 6
    # The next run reads every granule from the cache, with the same result.
    [again] = chl_latest_pass(ctx)
    assert len(downloaded) == 6
    assert again.meta == m


def test_latest_pass_all_cloudy_is_not_retried(monkeypatch):
    cfg = load_config()
    grid = display_grid(cfg)
    fake_pace(monkeypatch, {"2026-12-07T20:36:48": None})
    ctx = Context(cfg=cfg, at=datetime(2026, 12, 7, 23, tzinfo=UTC), grid=grid, sea=None)
    with pytest.raises(NoRetry, match="cloud, or only the swath edge"):
        chl_latest_pass(ctx)
