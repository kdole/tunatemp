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


# --- What a cached scene holds is pinned to SCENE_VERSION -----------------------------------------

LON = np.round(-124.01 + 0.02 * np.arange(6), 2)  # ACSPO 0.02° cell centres inside the bbox
LAT = np.round(37.01 + 0.02 * np.arange(5), 2)
PIN = LonLatGrid(lon=LON, lat=LAT)


def _l3(kelvin: bool):
    """A synthetic ACSPO L3 subset: lat descending, one hour, a gradient with a few bad pixels."""
    import xarray as xr

    lat = LAT[::-1]
    y, x = np.meshgrid(np.arange(lat.size), np.arange(LON.size), indexing="ij")
    sst = 14.0 + 0.37 * x + 0.113 * y + 0.0004 * x * y
    q = np.full(sst.shape, 5, np.int8)
    q[0, 1] = q[3, 4] = 3
    bias = np.where((x + y) % 3 == 0, np.nan, 0.01 * (x - y))
    sst = sst + (273.15 if kelvin else 0.0)
    dims = ("time", "lat", "lon")
    return xr.Dataset(
        {
            "sea_surface_temperature": (dims, sst[None]),
            "quality_level": (dims, q[None]),
            "sses_bias": (dims, bias[None]),
        },
        coords={"time": [np.datetime64("2026-12-04T17:00:00", "ns")], "lat": lat, "lon": LON},
    )


def _digest(*arrays) -> str:
    import hashlib

    h = hashlib.sha1()
    for a in arrays:
        h.update(sc.quantize(a).tobytes())
    return h.hexdigest()[:12]


def test_scene_readers_are_pinned_to_scene_version(tmp_path):
    """If this fails, cached scenes no longer match what the readers produce: bump
    `cache.SCENE_VERSION` (so runs start a fresh cache) and update the digest here."""
    from tunatemp.config import load_config
    from tunatemp.sources import goes, viirs

    cfg = load_config()
    h = np.datetime64("2026-12-04T17:00:00", "s")
    goes_sst = goes.hours_from_subset(_l3(kelvin=False), [h], PIN, 5)[h]
    path = tmp_path / "granule.nc"
    _l3(kelvin=True).to_netcdf(path)
    _, viirs_sst = viirs.read_granule(str(path), cfg, PIN, 5)
    assert np.isnan(goes_sst).sum() == 2 and np.isfinite(viirs_sst).sum() == 28
    assert (sc.SCENE_VERSION, _digest(goes_sst, viirs_sst)) == (1, "c1e6c25640bc")


def test_scene_version_is_part_of_the_cache_key(monkeypatch):
    before = sc.grid_tag(G, 5)
    monkeypatch.setattr(sc, "SCENE_VERSION", sc.SCENE_VERSION + 1)
    assert sc.grid_tag(G, 5) != before
