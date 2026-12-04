"""The committed land mask (ADR-019) loads without network and matches the region."""

import httpx
import numpy as np
import pytest

from tunatemp.config import load_config
from tunatemp.grid import mur_mask
from tunatemp.sources.erddap import check

CFG = load_config()


def test_static_mask_loads_offline(monkeypatch):
    def no_network(*a, **k):
        raise AssertionError("mur_mask tried to download")

    monkeypatch.setattr("tunatemp.sources.erddap.fetch_info", no_network)
    m = mur_mask(CFG)
    b = CFG.bbox
    lat, lon = m["latitude"].values, m["longitude"].values
    assert abs(lat.min() - b.lat_min) < 0.011 and abs(lat.max() - b.lat_max) < 0.011
    assert abs(lon.min() - b.lon_min) < 0.011 and abs(lon.max() - b.lon_max) < 0.011
    sea = (m.values == 1).mean()
    assert 0.6 < sea < 0.8  # ~73 % open sea, the rest land and lakes
    assert set(np.unique(m.values)) <= {1, 2, 4, 5, 8, 16}


def test_check_keeps_body_and_server():
    req = httpx.Request("GET", "https://example.test/erddap/info/x/index.json")
    resp = httpx.Response(
        403,
        request=req,
        headers={"server": "BigIP"},
        text="<html><body><h1>Forbidden</h1><p>Request blocked: rate limit</p></body></html>",
    )
    with pytest.raises(httpx.HTTPStatusError) as e:
        check(resp, "x info")
    msg = str(e.value)
    assert (
        "403" in msg and "BigIP" in msg and "Request blocked: rate limit" in msg and "<" not in msg
    )
    check(httpx.Response(200, request=req), "ok")  # no raise
