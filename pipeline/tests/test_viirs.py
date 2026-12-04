import sys
import types
from datetime import UTC, datetime

import numpy as np
import pytest

from tunatemp.config import load_config
from tunatemp.grid import analysis_grid
from tunatemp.sources import viirs

AT = datetime(2026, 12, 4, 13, tzinfo=UTC)
START = datetime(2026, 12, 1, 13, tzinfo=UTC)


def fake(monkeypatch, outcomes):
    """Granules named "<plat>-<i>"; `outcomes[plat]` lists True (downloads) / False (403)."""
    mod = types.ModuleType("earthaccess")
    mod.login = lambda **k: None

    def download(res, path, **kw):
        assert kw["pqdm_kwargs"] == {"exception_behaviour": "ignore"}
        return [
            f"{path}/{g}" if ok else RuntimeError(f"Download failed for {g}. Status code: 403")
            for g, ok in res
        ]

    mod.download = download
    monkeypatch.setitem(sys.modules, "earthaccess", mod)
    monkeypatch.setattr(
        viirs,
        "_search",
        lambda name, cfg, s, e: [(f"{name}-{i}", ok) for i, ok in enumerate(outcomes[name])],
    )
    monkeypatch.setattr(viirs, "SHORT_NAMES", {"n20": "n20", "n21": "n21"})
    monkeypatch.setattr(
        viirs,
        "granule_time",
        lambda r: np.datetime64("2026-12-03T10:00:00") + np.timedelta64(int(r[0][4:]), "m"),
    )

    def read(path, cfg, g, q):
        return np.datetime64("2026-12-03T10:00:00"), np.full(g.lat.shape + g.lon.shape, 15.0)

    monkeypatch.setattr(viirs, "read_granule", read)


def test_one_failed_granule_keeps_the_rest(monkeypatch, capsys):
    cfg = load_config()
    fake(monkeypatch, {"n20": [True, False, True], "n21": [True, True]})
    scenes, found = viirs.fetch_scenes(cfg, START, AT, analysis_grid(cfg))
    assert len(scenes) == 4
    assert found == {"n20": 3, "n20_failed": 1, "n21": 2}
    assert "1 of 3 granules failed to download" in capsys.readouterr().out


def test_one_platform_all_failed_keeps_the_other(monkeypatch):
    cfg = load_config()
    fake(monkeypatch, {"n20": [False, False], "n21": [True]})
    scenes, found = viirs.fetch_scenes(cfg, START, AT, analysis_grid(cfg))
    assert [s.source for s in scenes] == ["n21"]
    assert found["n20_failed"] == 2


def test_every_download_failed_raises(monkeypatch):
    cfg = load_config()
    fake(monkeypatch, {"n20": [False], "n21": [False, False]})
    with pytest.raises(RuntimeError, match="n20: all 1 downloads failed.*n21: all 2"):
        viirs.fetch_scenes(cfg, START, AT, analysis_grid(cfg))


def test_cached_granules_are_skipped_and_cloudy_ones_returned_as_empty(monkeypatch):
    cfg = load_config()
    fake(monkeypatch, {"n20": [True, True, True], "n21": [True]})
    cached = {("n20", np.datetime64("2026-12-03T10:01:00"))}
    got, found = viirs.fetch_granules(
        cfg, START, AT, analysis_grid(cfg), skip=lambda p, t: (p, t) in cached
    )
    assert [(x.source, str(x.key_time)) for x in got] == [
        ("n20", "2026-12-03T10:00:00"),
        ("n20", "2026-12-03T10:02:00"),
        ("n21", "2026-12-03T10:00:00"),
    ]
    assert found == {"n20": 3, "n20_cached": 1, "n21": 1}


def test_everything_cached_downloads_nothing_and_does_not_raise(monkeypatch):
    cfg = load_config()
    fake(monkeypatch, {"n20": [False], "n21": [False]})  # downloads would fail
    got, found = viirs.fetch_granules(cfg, START, AT, analysis_grid(cfg), skip=lambda p, t: True)
    assert got == [] and found == {"n20": 1, "n20_cached": 1, "n21": 1, "n21_cached": 1}
