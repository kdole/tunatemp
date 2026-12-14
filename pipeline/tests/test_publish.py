import gzip
import json
from datetime import UTC, datetime, timedelta

import numpy as np

from tunatemp import valuegrid as vg
from tunatemp.config import load_config
from tunatemp.layers import Layer, Vector
from tunatemp.publish import LocalStore, update_manifest
from tunatemp.run import run, with_retries

CFG = load_config()
NOW = datetime(2026, 12, 3, 15, 7, tzinfo=UTC)
REGION = {"bbox": [0, 0, 1, 1]}


def _run(t, published):
    return {"t": t, "published": published, "prefix": f"runs/{t}/x/", "layers": {}}


def test_manifest_replaces_same_hour_prunes_and_sorts():
    old = {
        "runs": [
            _run("2026-12-03T14Z", "2026-12-03T14:08:00Z"),
            _run("2026-12-03T15Z", "2026-12-03T15:02:00Z"),  # replaced by the new one
            _run("2026-11-04T10Z", "2026-11-04T10:00:00Z"),  # 29+ days old → dropped
            _run("2025-08-17T20Z", "2026-12-01T00:00:00Z"),  # archived hour, recent publish → kept
        ]
    }
    m = update_manifest(old, _run("2026-12-03T15Z", "2026-12-03T15:07:00Z"), REGION, NOW, 30)
    assert [r["t"] for r in m["runs"]] == ["2026-12-03T15Z", "2026-12-03T14Z", "2025-08-17T20Z"]
    assert m["runs"][0]["published"] == "2026-12-03T15:07:00Z"
    assert m["latest"] == "2026-12-03T15Z" and m["schema"] == 1
    assert update_manifest(None, _run("a", "2026-12-03T15:07:00Z"), REGION, NOW, 30)["latest"]


def test_with_retries():
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise OSError("503")
        return "ok"

    assert with_retries(flaky, attempts=3, sleep=lambda s: None) == "ok"
    calls.clear()
    try:
        with_retries(lambda: flaky() and 1 / 0, attempts=2, sleep=lambda s: None)
    except OSError:
        pass
    else:
        raise AssertionError("should have raised")


FRONTS = {
    "type": "FeatureCollection",
    "properties": {"window_h": 24},
    "features": [
        {
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": [[-124.0, 38.0], [-124.0, 38.2]]},
            "properties": {"length_km": 22.2},
        }
    ],
}


def _fake_sst(ctx):
    v = np.full(ctx.grid.shape, 15.5)
    return [
        Layer("sst_24h", v, vg.SST_C, {"data_time": "2026-12-03T12:00:00Z"}),
        Vector("fronts_24h", FRONTS, {"window_h": 24, "features": 1}),
    ]


def _counted(calls):
    def fn(ctx):
        calls.append(1)
        raise TimeoutError("down")

    fn.retries_inside = True
    return fn


def _broken(ctx):
    raise TimeoutError("source down")


def test_run_publishes_with_a_missing_group(tmp_path, monkeypatch):
    monkeypatch.setattr("tunatemp.run.open_sea_mask", lambda cfg, lon, lat: None)
    store = LocalStore(tmp_path)
    at = datetime(2026, 12, 3, 15, tzinfo=UTC)
    fns = {"sst": (_fake_sst, True), "chl": (_broken, False)}
    assert run(CFG, at, store, group_fns=fns, attempts=2, sleep=lambda s: None) == 0

    m = json.loads((tmp_path / "manifest.json").read_text())
    r = m["runs"][0]
    assert r["t"] == "2026-12-03T15Z" and r["prefix"].startswith("runs/2026-12-03T15Z/")
    assert (
        r["layers"]["chl"]["status"] == "missing" and "source down" in r["layers"]["chl"]["error"]
    )
    sst = r["layers"]["sst_24h"]
    assert sst["status"] == "ok" and sst["grid"] == r["prefix"] + "sst_24h.grid.bin"
    header = json.loads((tmp_path / sst["header"]).read_text())
    values = vg.decode((tmp_path / sst["grid"]).read_bytes(), header)
    assert np.allclose(values, 15.5)
    assert (tmp_path / sst["grid"]).read_bytes()[:2] == b"\x1f\x8b"  # stored gzip
    assert gzip.decompress((tmp_path / sst["grid"]).read_bytes())
    fronts = r["layers"]["fronts_24h"]
    assert fronts["status"] == "ok" and fronts["features"] == 1 and fronts["group"] == "sst"
    assert fronts["geojson"] == r["prefix"] + "fronts_24h.geojson"
    assert json.loads(gzip.decompress((tmp_path / fronts["geojson"]).read_bytes())) == FRONTS


def test_group_that_retries_inside_is_called_once(tmp_path, monkeypatch):
    monkeypatch.setattr("tunatemp.run.open_sea_mask", lambda cfg, lon, lat: None)
    calls: list[int] = []
    fns = {"sst": (_fake_sst, True), "x": (_counted(calls), False)}
    at = datetime(2026, 12, 3, 15, tzinfo=UTC)
    assert run(CFG, at, LocalStore(tmp_path), group_fns=fns, attempts=3, sleep=lambda s: None) == 0
    assert len(calls) == 1


def test_run_without_sst_publishes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr("tunatemp.run.open_sea_mask", lambda cfg, lon, lat: None)
    fns = {"sst": (_broken, True), "chl": (_fake_sst, False)}
    at = datetime(2026, 12, 3, 15, tzinfo=UTC) - timedelta(hours=1)
    rc = run(CFG, at, LocalStore(tmp_path), group_fns=fns, attempts=1, sleep=lambda s: None)
    assert rc == 1 and not (tmp_path / "manifest.json").exists()


def test_failed_group_marks_each_of_its_layers_missing(tmp_path, monkeypatch):
    monkeypatch.setattr("tunatemp.run.open_sea_mask", lambda cfg, lon, lat: None)

    def broken_mur(ctx):
        raise TimeoutError("ERDDAP 403")

    broken_mur.layer_names = lambda cfg: ["mur_bg"]
    store = LocalStore(tmp_path)
    at = datetime(2026, 12, 3, 15, tzinfo=UTC)
    fns = {"sst": (_fake_sst, True), "mur": (broken_mur, False)}
    assert run(CFG, at, store, group_fns=fns, attempts=1, sleep=lambda s: None) == 0
    layers = json.loads((tmp_path / "manifest.json").read_text())["runs"][0]["layers"]
    assert layers["mur"]["status"] == "missing"
    assert layers["mur_bg"] == {
        "status": "missing",
        "group": "mur",
        "error": "TimeoutError: ERDDAP 403",
    }


def test_real_groups_declare_their_layer_names():
    from tunatemp.layers import GROUPS

    names = {g: fn.layer_names(CFG) for g, (fn, _) in GROUPS.items()}
    assert names["mur"] == ["mur_bg"]
    assert {"sst_24h", "sst_72h_age", "fronts_24h", "isotherms_72h"} <= set(names["sst"])


def test_hung_group_is_abandoned_and_the_run_still_publishes(tmp_path, monkeypatch):
    import threading

    from tunatemp.config import Config

    monkeypatch.setattr("tunatemp.run.open_sea_mask", lambda cfg, lon, lat: None)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    release = threading.Event()

    def hung(ctx):
        release.wait(10)
        return []

    hung.layer_names = lambda cfg: ["chl_gapfilled"]
    raw = {**CFG.raw, "run": {"budget_s": 600, "sst_timeout_s": 5, "group_timeout_s": 0.2}}
    cfg = Config(bbox=CFG.bbox, raw=raw)
    fns = {"sst": (_fake_sst, True), "chl": (hung, False)}
    at = datetime(2026, 12, 3, 15, tzinfo=UTC)
    assert run(cfg, at, LocalStore(tmp_path), group_fns=fns, attempts=1, sleep=lambda s: None) == 0
    release.set()
    r = json.loads((tmp_path / "manifest.json").read_text())["runs"][0]
    assert r["layers"]["chl"]["status"] == "missing"
    assert "chl still running after 0s; abandoned" in r["layers"]["chl"]["error"]
    assert r["layers"]["chl_gapfilled"]["status"] == "missing"
    assert r["info"]["groups"]["sst"]["status"] == "ok"
    assert r["info"]["groups"]["chl"]["status"] == "missing"
    assert r["info"]["ci_run"] == "https://github.com/o/r/actions/runs/123"
    summary = (tmp_path / "summary.md").read_text()
    assert "published, 1 of 2 groups missing" in summary and "| chl | missing |" in summary


def test_groups_after_the_budget_are_not_started(tmp_path, monkeypatch):
    from tunatemp.config import Config

    monkeypatch.setattr("tunatemp.run.open_sea_mask", lambda cfg, lon, lat: None)
    calls: list[int] = []
    raw = {**CFG.raw, "run": {"budget_s": 10}}  # < MIN_GROUP_S: nothing may start
    cfg = Config(bbox=CFG.bbox, raw=raw)
    fns = {"sst": (_counted(calls), True)}
    at = datetime(2026, 12, 3, 15, tzinfo=UTC)
    assert run(cfg, at, LocalStore(tmp_path), group_fns=fns, attempts=1, sleep=lambda s: None) == 1
    assert calls == []


def _ok(prefix, name, **extra):
    return {"status": "ok", "grid": f"{prefix}{name}.grid.bin", "header": "h", **extra}


def test_carry_forward_takes_the_newest_complete_run_within_the_limit():
    from tunatemp.run import carry_forward

    m = {
        "runs": [
            {"t": "2026-12-04T22Z", "layers": {"a": _ok("p22/", "a"), "b": _ok("p22/", "b")}},
            {"t": "2026-12-04T20Z", "layers": {"a": _ok("p20/", "a"), "b": {"status": "missing"}}},
            {
                "t": "2026-12-04T19Z",
                "layers": {
                    "a": _ok("p17/", "a", carried_from="2026-12-04T17Z"),
                    "b": _ok("p17/", "b", carried_from="2026-12-04T17Z"),
                },
            },
            {"t": "2026-12-04T17Z", "layers": {"a": _ok("p17/", "a"), "b": _ok("p17/", "b")}},
        ]
    }
    at = datetime(2026, 12, 4, 21, tzinfo=UTC)  # 22Z is after the run hour: ignored
    layers, origin = carry_forward(m, at, ["a", "b"], 6)
    assert origin == "2026-12-04T17Z"  # 20Z lacks b; 19Z had carried from 17Z
    assert layers["a"]["grid"] == "p17/a.grid.bin" and layers["b"]["carried_from"] == origin
    assert carry_forward(m, at, ["a", "b"], 3) is None  # 17Z data is 4 h old
    assert carry_forward(None, at, ["a"], 6) is None
    assert carry_forward(m, at, ["a"], 0) is None


def _chl(ctx):
    return [Layer("chl_x", np.full(ctx.grid.shape, 0.5), vg.CHL, {"data_date": "2026-12-02"})]


_chl.layer_names = lambda cfg: ["chl_x"]  # type: ignore[attr-defined]


def _chl_broken(ctx):
    raise TimeoutError("copernicus down")


_chl_broken.layer_names = lambda cfg: ["chl_x"]  # type: ignore[attr-defined]


def test_failed_group_reuses_the_previous_runs_layers(tmp_path, monkeypatch):
    monkeypatch.setattr("tunatemp.run.open_sea_mask", lambda cfg, lon, lat: None)
    ticks = iter(range(100))

    class Clock(datetime):  # each publish a minute apart, so each gets its own folder
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 3, 16, 5, tzinfo=UTC) + timedelta(minutes=next(ticks))

    monkeypatch.setattr("tunatemp.run.datetime", Clock)
    store = LocalStore(tmp_path)
    kw = {"attempts": 1, "sleep": lambda s: None}
    t15 = datetime(2026, 12, 3, 15, tzinfo=UTC)
    assert (
        run(CFG, t15, store, group_fns={"sst": (_fake_sst, True), "chl": (_chl, False)}, **kw) == 0
    )
    broken = {"sst": (_fake_sst, True), "chl": (_chl_broken, False)}
    # Next hour: chl fails and the 15Z layer is reused.
    assert run(CFG, t15 + timedelta(hours=1), store, group_fns=broken, **kw) == 0
    m = json.loads((tmp_path / "manifest.json").read_text())
    r16, r15 = m["runs"]
    assert r16["layers"]["chl_x"]["status"] == "ok"
    assert r16["layers"]["chl_x"]["carried_from"] == "2026-12-03T15Z"
    assert r16["layers"]["chl_x"]["grid"] == r15["layers"]["chl_x"]["grid"]
    assert (
        r16["layers"]["chl"]["status"] == "carried"
        and "copernicus" in r16["layers"]["chl"]["error"]
    )
    assert r16["info"]["groups"]["chl"]["status"] == "carried"
    # A re-run of 15Z that fails keeps the first 15Z publish's layer instead of losing it.
    assert run(CFG, t15, store, group_fns=broken, **kw) == 0
    m = json.loads((tmp_path / "manifest.json").read_text())
    r15b = next(r for r in m["runs"] if r["t"] == "2026-12-03T15Z")
    assert r15b["prefix"] != r15["prefix"]
    assert r15b["layers"]["chl_x"]["grid"] == r15["layers"]["chl_x"]["grid"]


def test_latest_json_is_the_manifest_with_only_the_newest_run(tmp_path):
    from tunatemp.publish import publish_run

    store = LocalStore(tmp_path)
    files = {"x.grid.bin": (b"\0", "application/octet-stream", None)}
    layers = {"x": {"status": "ok", "grid": "{prefix}x.grid.bin"}}
    for hour in (14, 15):
        at = datetime(2026, 12, 3, hour, tzinfo=UTC)
        now = datetime(2026, 12, 3, hour, 7, tzinfo=UTC)
        publish_run(store, at, files, layers, REGION, 30, now=now)
    full = json.loads((tmp_path / "manifest.json").read_text())
    latest = json.loads((tmp_path / "latest.json").read_text())
    assert [r["t"] for r in full["runs"]] == ["2026-12-03T15Z", "2026-12-03T14Z"]
    assert latest["runs"] == full["runs"][:1]
    assert {k: v for k, v in latest.items() if k != "runs"} == {
        k: v for k, v in full.items() if k != "runs"
    }
