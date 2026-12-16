import json
from pathlib import Path

import numpy as np
import pytest
import xarray as xr

from tunatemp.config import BBox
from tunatemp.sources import erddap

BBOX = BBox(lon_min=-126.55, lat_min=36.2, lon_max=-121.7, lat_max=40.35)
SERVER = "https://example.org/erddap"


def info_json(lon_range="-179.99, 180.0", extra_dim=False):
    rows = [
        ["attribute", "NC_GLOBAL", "title", "String", "Test"],
        ["dimension", "time", "", "double", "nValues=2"],
        ["attribute", "time", "actual_range", "double", "1.0E9, 1.7E9"],
    ]
    dims = "time, latitude, longitude"
    if extra_dim:
        rows.append(["dimension", "altitude", "", "double", "nValues=1"])
        dims = "time, altitude, latitude, longitude"
    rows += [
        ["dimension", "latitude", "", "float", "nValues=10"],
        ["attribute", "latitude", "actual_range", "float", "-89.99, 89.99"],
        ["dimension", "longitude", "", "float", "nValues=10"],
        ["attribute", "longitude", "actual_range", "float", lon_range],
        ["variable", "sst", "", "float", dims],
    ]
    return {
        "table": {
            "columnNames": ["Row Type", "Variable Name", "Attribute Name", "Data Type", "Value"],
            "rows": rows,
        }
    }


def test_parse_info_dimensions_and_variables():
    info = erddap.parse_info(SERVER, "ds", info_json(extra_dim=True))
    assert [d.name for d in info.dimensions] == ["time", "altitude", "latitude", "longitude"]
    assert info.variables["sst"] == ["time", "altitude", "latitude", "longitude"]
    assert info.attributes["title"] == "Test"
    assert not info.lon360
    assert info.time_coverage_end.year == 2023


def test_lon180_grid_overshooting_180_is_not_lon360():
    info = erddap.parse_info(SERVER, "ds", info_json(lon_range="-180.01875, 180.01875"))
    assert not info.lon360


def test_subset_query_ascending_lat_lon180():
    info = erddap.parse_info(SERVER, "ds", info_json())
    q = erddap.subset_query(info, ["sst"], BBOX)
    assert q == "sst[(last)][(36.2):(40.35)][(-126.55):(-121.7)]"


def test_subset_query_descending_lat_lon360_extra_dim_time_range():
    info = erddap.parse_info(SERVER, "ds", info_json(lon_range="0.0, 359.99", extra_dim=True))
    info.dim(erddap.LAT_NAMES).descending = True
    assert info.lon360
    q = erddap.subset_query(info, ["sst"], BBOX, time=("2023-11-01", "2023-11-02"))
    assert q == "sst[(2023-11-01):(2023-11-02)][0][(40.35):(36.2)][(233.45):(238.3)]"


def test_time_range_past_newest_becomes_last():
    # info_json's time actual_range ends at 1.7e9 s = 2023-11-14T22:13:20Z
    info = erddap.parse_info(SERVER, "ds", info_json())
    q = erddap.subset_query(info, ["sst"], BBOX, time=("2023-11-14T00:00Z", "2023-11-15T00:00Z"))
    assert q.startswith("sst[(2023-11-14T00:00Z):(last)]")
    q = erddap.subset_query(info, ["sst"], BBOX, time=("2023-11-13T00:00", "2023-11-14T00:00"))
    assert q.startswith("sst[(2023-11-13T00:00):(2023-11-14T00:00)]")
    # Exactly the advertised newest time also becomes (last) (upwell's metadata can run ahead).
    q = erddap.subset_query(info, ["sst"], BBOX, time=("2023-11-14T00:00Z", "2023-11-14T22:13:20Z"))
    assert q.startswith("sst[(2023-11-14T00:00Z):(last)]")


def test_griddap_url_percent_encodes_brackets():
    info = erddap.parse_info(SERVER, "ds", info_json())
    url = erddap.griddap_url(info, "sst[(last)][(36.2):(40.35)]")
    assert url == f"{SERVER}/griddap/ds.nc?sst%5B(last)%5D%5B(36.2):(40.35)%5D"


def test_to_lon180_converts_and_sorts():
    ds = xr.Dataset(
        {"v": ("longitude", np.arange(4.0))}, coords={"longitude": [233.0, 234.0, 235.0, 236.0]}
    )
    out = erddap.to_lon180(ds)
    np.testing.assert_allclose(out.longitude, [-127.0, -126.0, -125.0, -124.0])
    np.testing.assert_allclose(out.v, np.arange(4.0))


@pytest.mark.network
def test_live_mur_info():
    info = erddap.fetch_info("https://coastwatch.pfeg.noaa.gov/erddap", "jplMURSST41")
    assert "analysed_sst" in info.variables
    assert not info.dim(erddap.LAT_NAMES).descending


def test_info_fixture_roundtrip(tmp_path: Path):
    # parse_info only needs plain JSON; make sure it survives serialization.
    p = tmp_path / "info.json"
    p.write_text(json.dumps(info_json()))
    info = erddap.parse_info(SERVER, "ds", json.loads(p.read_text()))
    assert info.dim(erddap.LON_NAMES).actual_range == (-179.99, 180.0)


def _mock_client(handler):
    import httpx

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_blacklist_403_is_not_retried_and_skips_the_host():
    import httpx

    from tunatemp.util import NoRetry, with_retries

    erddap.reset_hosts()
    calls = []

    def handler(req):
        calls.append(str(req.url))
        return httpx.Response(
            403, text='Error { message="Your IP address is on this ERDDAP\'s request blacklist." }'
        )

    client = _mock_client(handler)
    with pytest.raises(NoRetry, match="blacklist"):
        with_retries(
            lambda: erddap.fetch_info(SERVER, "goes_west", client), attempts=3, sleep=lambda s: None
        )
    assert len(calls) == 1  # no retries
    # A later group on the same host fails at once, without a request.
    with pytest.raises(NoRetry, match="skipped jplMURSST41 info: example.org refused us with 403"):
        erddap.fetch_info(SERVER, "jplMURSST41", client)
    assert len(calls) == 1
    erddap.reset_hosts()


def test_host_marked_down_after_repeated_connect_failures():
    import httpx

    from tunatemp.util import NoRetry, with_retries

    erddap.reset_hosts()
    calls = []

    def handler(req):
        calls.append(1)
        raise httpx.ConnectTimeout("timed out", request=req)

    client = _mock_client(handler)
    with pytest.raises(NoRetry, match="example.org failed 3 requests in a row"):
        with_retries(
            lambda: erddap.fetch_info(SERVER, "goes_west", client), attempts=5, sleep=lambda s: None
        )
    assert len(calls) == erddap.HOST_DOWN_AFTER
    with pytest.raises(NoRetry, match="failed 3 requests in a row"):
        erddap.fetch_info(SERVER, "ucsdHfrW6", client)
    assert len(calls) == erddap.HOST_DOWN_AFTER
    erddap.reset_hosts()


def test_redirect_to_a_down_host_fails_at_once():
    # upwell answers griddap with a 302 to CoastWatch (2026-12-14); with CoastWatch down, the
    # fallback must not wait out a CoastWatch connect timeout on every attempt.
    import httpx

    from tunatemp.util import NoRetry

    erddap.reset_hosts()
    erddap._hosts["coastwatch.example"] = erddap._Host(down="failed 3 requests in a row")
    calls = []

    def handler(req):
        calls.append(req.url.host)
        return httpx.Response(302, headers={"location": "https://coastwatch.example/erddap/x"})

    with pytest.raises(NoRetry, match="skipped d: coastwatch.example failed 3"):
        erddap._get(_mock_client(handler), "https://upwell.example/erddap/x", "d")
    assert calls == ["upwell.example"]
    erddap.reset_hosts()


def test_redirect_is_followed_and_failures_count_against_the_target():
    import httpx

    from tunatemp.util import NoRetry

    erddap.reset_hosts()

    def handler(req):
        if req.url.host == "upwell.example":
            return httpx.Response(302, headers={"location": "https://coastwatch.example/erddap/x"})
        if req.url.path == "/erddap/x":
            raise httpx.ConnectTimeout("timed out", request=req)
        return httpx.Response(200, text="ok")

    client = _mock_client(handler)
    for i in range(erddap.HOST_DOWN_AFTER):
        last = i == erddap.HOST_DOWN_AFTER - 1
        with pytest.raises(NoRetry if last else httpx.ConnectTimeout):
            erddap._get(client, "https://upwell.example/erddap/x", "d")
    assert erddap._hosts["coastwatch.example"].down
    assert not erddap._hosts["upwell.example"].down

    erddap.reset_hosts()
    hops = iter(["/b", "/c"])

    def chain(req):
        if req.url.path in ("/a", "/b"):
            return httpx.Response(302, headers={"location": next(hops)})
        return httpx.Response(200, text="done")

    r = erddap._get(_mock_client(chain), "https://upwell.example/a", "d")
    assert r.text == "done" and r.url.path == "/c"
    erddap.reset_hosts()


def test_403_after_a_redirect_marks_the_target_down():
    import httpx

    from tunatemp.util import NoRetry

    erddap.reset_hosts()

    def handler(req):
        if req.url.host == "upwell.example":
            return httpx.Response(302, headers={"location": "https://coastwatch.example/erddap/x"})
        return httpx.Response(403, text="blacklist")

    with pytest.raises(NoRetry):
        erddap._get(_mock_client(handler), "https://upwell.example/erddap/x", "d")
    assert erddap._hosts["coastwatch.example"].down
    assert not erddap._hosts["upwell.example"].down
    erddap.reset_hosts()


def test_describe_error_adds_url_and_cause():
    import httpx

    from tunatemp.util import describe_error

    req = httpx.Request("GET", "https://coastwatch.example/erddap/info/x/index.json")
    try:
        try:
            raise TimeoutError("timed out")
        except TimeoutError as inner:
            raise httpx.ConnectError("[Errno 101] Network is unreachable", request=req) from inner
    except httpx.ConnectError as e:
        msg = describe_error(e)
    assert msg.startswith("ConnectError: [Errno 101] Network is unreachable")
    assert "[GET https://coastwatch.example/erddap/info/x/index.json]" in msg
    assert "(cause: TimeoutError: timed out)" in msg
    assert describe_error(ValueError("x")) == "ValueError: x"


def test_unknown_dataset_404_is_not_retried_and_leaves_the_host_up():
    import httpx

    from tunatemp.util import NoRetry, with_retries

    erddap.reset_hosts()
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(
            404, text='Error { code=404; message="Not Found: Currently unknown datasetID=x"; }'
        )

    client = _mock_client(handler)
    with pytest.raises(NoRetry, match="unknown datasetID"):
        with_retries(
            lambda: erddap.fetch_info(SERVER, "x", client), attempts=3, sleep=lambda s: None
        )
    assert len(calls) == 1
    assert not erddap._hosts["example.org"].down
    erddap.reset_hosts()


def _info(server):
    return erddap.DatasetInfo(server, "d", [])


def test_from_servers_falls_back_to_the_next_server(monkeypatch, capsys):
    from tunatemp.util import NoRetry

    def fetch_info(server, dataset_id):
        if "first" in server:
            raise NoRetry("ERDDAP 403 blacklist")
        return _info(server)

    monkeypatch.setattr(erddap, "fetch_info", fetch_info)
    got = erddap.from_servers(["https://first/erddap", "https://second/erddap"], "d", lambda i: i)
    assert got.server == "https://second/erddap"
    assert "first failed" in capsys.readouterr().out


def test_from_servers_retries_only_if_some_server_might_recover(monkeypatch):
    from tunatemp.util import NoRetry

    servers = ["https://first/erddap", "https://second/erddap"]
    monkeypatch.setattr(erddap, "fetch_info", lambda s, d: (_ for _ in ()).throw(NoRetry("403")))
    with pytest.raises(NoRetry, match=r"first: NoRetry: 403 \| second: NoRetry: 403"):
        erddap.from_servers(servers, "d", lambda i: i)

    def mixed(server, dataset_id):
        if "first" in server:
            raise NoRetry("403")
        raise TimeoutError("read timed out")

    monkeypatch.setattr(erddap, "fetch_info", mixed)
    with pytest.raises(RuntimeError, match="second: TimeoutError") as e:
        erddap.from_servers(servers, "d", lambda i: i)
    assert not isinstance(e.value, NoRetry)


@pytest.mark.parametrize("follow", [True, False])  # as the buoys do, and as `_get` does
@pytest.mark.parametrize(
    "target",
    ["http://coastwatch.pfeg.noaa.gov/x", "https://evil.example/x", "https://evilnoaa.gov/x"],
)
def test_redirects_stay_on_noaa_over_https(target, follow):
    import httpx

    from tunatemp.util import NoRetry

    erddap.reset_hosts()
    calls = []

    def handler(req):
        calls.append(str(req.url))
        return httpx.Response(302, headers={"location": target})

    with erddap._client() as real:
        hooks = real.event_hooks
    client = httpx.Client(transport=httpx.MockTransport(handler), event_hooks=hooks)
    start = "https://upwell.pfeg.noaa.gov/x"
    with pytest.raises(NoRetry, match="refused a request outside"):
        client.get(start, follow_redirects=True) if follow else erddap._get(client, start, "d")
    assert calls == [start]
    erddap.reset_hosts()


def test_published_errors_have_no_signed_urls():
    from tunatemp.util import describe_error

    signed = "/f.nc?A-userid=me&Expires=1&Signature=SIG~_-"
    for text in (
        f"403 Client Error: Forbidden for url: https://x.cloudfront.net{signed}",
        f"HTTPSConnectionPool(host='x.cloudfront.net', port=443): Max retries exceeded with url: "
        f"{signed} (Caused by ResetError)",
        f"[GET https://x.cloudfront.net:443{signed}]",
        f"https://noaa.gov.evil.example{signed}",
    ):
        msg = describe_error(RuntimeError(text))
        assert "/f.nc?…" in msg and "SIG" not in msg and "userid" not in msg
    kept = "[GET https://coastwatch.pfeg.noaa.gov/erddap/griddap/x.json?latitude%5B0%5D]"
    assert kept in describe_error(RuntimeError(kept))
