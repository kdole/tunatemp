"""sst_composite with the scene cache and the GOES fallback (sources stubbed)."""

from datetime import UTC, datetime

import numpy as np
import pytest

from tunatemp.config import load_config
from tunatemp.grid import analysis_grid, display_grid
from tunatemp.layers import Context, sst_composite
from tunatemp.publish import LocalStore
from tunatemp.sources import goes, viirs
from tunatemp.util import NoRetry

CFG = load_config()
AG = analysis_grid(CFG)
H = np.datetime64("2026-12-04T10:00:00")


def field(offset=0.0):
    lon = AG.lon[None, :]
    return np.broadcast_to(14.0 + offset + (lon - AG.lon[0]) * 0.5, AG.shape).copy()


def ctx(store, hour):
    at = datetime(2026, 12, 4, hour, tzinfo=UTC)
    g = display_grid(CFG)
    return Context(CFG, at, g, None, attempts=1, sleep=lambda s: None, store=store)


@pytest.fixture
def calls(monkeypatch):
    log = {"erddap": [], "podaac": [], "viirs_skip": []}
    state = {"erddap": "ok", "podaac": "fail"}

    def erddap(cfg, hours, g):
        log["erddap"].append(list(hours))
        if state["erddap"] != "ok":
            raise NoRetry("ERDDAP 403 blacklist")
        # Clear at 10Z and 11Z; earlier hours cloudy; nothing published after 11Z yet.
        last = H + np.timedelta64(1, "h")
        return {h: field() if h >= H else None for h in hours if h <= last}

    def podaac(cfg, hours, g, max_files):
        log["podaac"].append(list(hours))
        if state["podaac"] != "ok":
            raise RuntimeError("PO.DAAC down")
        return {max(hours): field(0.2)}

    def granules(cfg, start, end, g, plats, skip):
        t = np.datetime64("2026-12-04T09:10:00")
        log["viirs_skip"].append(skip("n20", t))
        if skip("n20", t):
            return [], {"n20": 1, "n20_cached": 1, "n21": 0}
        return [viirs.Granule("n20", t, t, field(0.1))], {"n20": 1, "n21": 0}

    monkeypatch.setattr(goes, "fetch_erddap", erddap)
    monkeypatch.setattr(goes, "fetch_podaac", podaac)
    monkeypatch.setattr(viirs, "fetch_granules", granules)
    return log, state


def _meta(out):
    return next(x for x in out if x.name == "sst_24h").meta


def test_later_runs_use_cached_scenes_when_sources_fail(tmp_path, calls):
    log, state = calls
    store = LocalStore(tmp_path)
    m = _meta(sst_composite(ctx(store, 12)))
    assert m["scenes"] == {"goes18": 2, "n20": 1}
    assert m["fetch"]["goes18"] == {"cached": 0, "new": 2, "missing_h": 72, "via": "coastwatch"}
    assert "source_errors" not in m

    # Next hour: CoastWatch refuses, PO.DAAC is down, VIIRS has nothing new.
    state["erddap"] = "blocked"
    m = _meta(sst_composite(ctx(store, 13)))
    assert m["scenes"] == {"goes18": 2, "n20": 1}  # all from the cache
    assert m["fetch"]["goes18"]["cached"] == 2 and m["fetch"]["n20"] == {"cached": 1, "new": 0}
    # Only hours not settled before were asked for: 12Z, 13Z (and 10Z/11Z came from the cache).
    assert [str(h) for h in log["erddap"][-1]] == ["2026-12-04T12:00:00", "2026-12-04T13:00:00"]
    assert log["viirs_skip"] == [False, True]
    assert "source_errors" not in m  # degraded, not missing: the app shouldn't say "missing"
    assert "used 2 cached scenes" in m["source_notes"]["goes18"]
    assert "PO.DAAC down" in m["source_notes"]["goes18"]


def test_goes_falls_back_to_podaac(tmp_path, calls):
    log, state = calls
    state["erddap"], state["podaac"] = "blocked", "ok"
    m = _meta(sst_composite(ctx(LocalStore(tmp_path), 12)))
    assert log["podaac"] and m["fetch"]["goes18"]["via"] == "podaac"
    assert m["newest"]["goes18"] == "2026-12-04T12:00:00Z"
    assert "used PO.DAAC" in m["source_notes"]["goes18"] and "source_errors" not in m


def test_goes_missing_everywhere_is_reported(tmp_path, calls):
    log, state = calls
    state["erddap"] = "blocked"
    m = _meta(sst_composite(ctx(LocalStore(tmp_path), 12)))
    assert m["scenes"] == {"n20": 1}
    err = m["source_errors"]["goes18"]
    assert "CoastWatch" in err and "PO.DAAC" in err


def test_hours_in():
    s, e = datetime(2026, 12, 4, 10, 30, tzinfo=UTC), datetime(2026, 12, 4, 13, tzinfo=UTC)
    assert [str(h)[11:13] for h in goes.hours_in(s, e)] == ["11", "12", "13"]
    s = datetime(2026, 12, 4, 10, tzinfo=UTC)
    assert [str(h)[11:13] for h in goes.hours_in(s, e)] == ["11", "12", "13"]
