import numpy as np

from tunatemp import cache as sc
from tunatemp.grid import LonLatGrid
from tunatemp.publish import LocalStore

G = LonLatGrid(lon=np.array([-124.01, -123.99, -123.97]), lat=np.array([37.01, 37.03]))
T = np.datetime64("2026-12-04T17:00:00")


def test_ids_round_trip():
    assert sc.scene_id(T) == "20261204T170000"
    assert sc.id_time("20261204T170000") == T


def test_encode_keeps_thousandths_and_nan_and_empty_markers():
    a = np.array([[15.2341, np.nan, -1.5], [20.0, 32.3456, np.nan]])
    t, b = sc.decode(sc.encode(T, a))
    assert t == T
    assert np.allclose(b, a, atol=0.0005, equal_nan=True)
    assert sc.decode(sc.encode(T, np.full((2, 3), np.nan)))[1] is None
    assert sc.decode(sc.encode(T, None))[1] is None


def test_scene_cache_put_load_and_prune(tmp_path):
    store = LocalStore(tmp_path)
    c = sc.SceneCache(store, G, 5)
    a = np.full(G.shape, 14.0)
    c.put("goes18", T, a)
    c.put("goes18", T + np.timedelta64(1, "h"), None)  # cloudy hour: marker only
    c.put("n20", T - np.timedelta64(5, "D"), a)
    c.put("n21", T + np.timedelta64(3, "s"), a, key_t=T)  # file time ≠ catalogue time

    fresh = sc.SceneCache(store, G, 5)  # a later run
    assert fresh.ids("goes18") == {"20261204T170000", "20261204T180000"}
    got = fresh.load("goes18", T - np.timedelta64(1, "h"), T + np.timedelta64(2, "h"))
    assert [(s.source, s.time) for s in got] == [("goes18", T)]
    assert np.allclose(got[0].sst, 14.0)
    assert fresh.ids("n21") == {"20261204T170000"}
    assert fresh.load("n21", T - np.timedelta64(1, "h"), T)[0].time == T + np.timedelta64(3, "s")
    # Another grid or quality threshold doesn't see these scenes.
    assert sc.SceneCache(store, G, 4).ids("goes18") == set()

    assert fresh.prune(T - np.timedelta64(1, "D")) == 1
    assert store.list(f"{sc.PREFIX}/") and not sc.SceneCache(store, G, 5).ids("n20")


def test_unreadable_entry_is_skipped_and_forgotten(tmp_path):
    store = LocalStore(tmp_path)
    c = sc.SceneCache(store, G, 5)
    c.put("goes18", T, np.full(G.shape, 14.0))
    key = store.list(f"{sc.PREFIX}/")[0]
    (tmp_path / key).write_bytes(b"not npz")
    c = sc.SceneCache(store, G, 5)
    assert c.load("goes18", T - np.timedelta64(1, "h"), T) == []
    assert c.ids("goes18") == set()  # so the hour is downloaded again


def test_no_store_means_no_cache():
    c = sc.SceneCache(None, G, 5)
    c.put("goes18", T, np.full(G.shape, 14.0))
    assert (
        c.ids("goes18") == set()
        and c.load("goes18", T - np.timedelta64(1, "h"), T) == []
        and c.prune(T) == 0
    )
