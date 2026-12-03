import numpy as np
import pytest

from tunatemp.composite import SOURCE_CODE
from tunatemp.fronts import (
    FrontParams,
    GeoGrid,
    detect_fronts,
    isotherms,
    simplify,
    smooth_masked,
    trace_lines,
)

# 0.02° grid, 150 × 150 cells (~330 km N–S) around 38 N.
G = GeoGrid(
    lon=np.round(-125.0 + 0.01 + 0.02 * np.arange(150), 6),
    lat=np.round(37.0 + 0.01 + 0.02 * np.arange(150), 6),
)
lon2, lat2 = np.meshgrid(G.lon, G.lat)
P = FrontParams()  # config defaults: σ 2 km, 0.15 °C/km, 10 km
SEA = np.ones(lon2.shape, bool)
GOES = SOURCE_CODE["goes18"]


def km_east(lon):
    return (lon - G.lon[75]) * 111.195 * np.cos(np.deg2rad(38.5))


def step(x_km, dt=1.5, width_km=3.0):
    return 15.0 + dt / 2 * np.tanh(x_km / width_km)


def run(sst, hours=None, source=None, sea=SEA, p=P):
    hours = np.zeros(sst.shape) if hours is None else hours
    source = np.full(sst.shape, GOES, np.int8) if source is None else source
    return detect_fronts(sst, hours, source, sea, G, p)


def test_n_s_front_is_found_where_it_is():
    sst = step(km_east(lon2))
    r = run(sst)
    assert r.lines, "expected a front"
    lons = np.array([c[0] for f in r.lines for c in f["geometry"]["coordinates"]])
    assert np.all(np.abs(lons - G.lon[75]) < 0.03)  # within ~1.5 cells of the true position
    assert sum(f["properties"]["length_km"] for f in r.lines) > 250
    dts = [f["properties"]["dt_c"] for f in r.lines]
    assert all(1.0 < d < 1.6 for d in dts)  # warm side minus cold side ≈ the 1.5 °C step


def test_diagonal_front_with_noise_is_one_piece():
    rng = np.random.default_rng(0)
    x = km_east(lon2) * np.cos(np.pi / 4) + (lat2 - G.lat[75]) * 111.195 * np.sin(np.pi / 4)
    sst = step(x, dt=2.0) + rng.normal(0, 0.03, lon2.shape)
    r = run(sst)
    pieces = {f["properties"]["id"] for f in r.lines}
    assert len(pieces) == 1
    assert max(f["properties"]["piece_km"] for f in r.lines) > 300


def test_weak_gradient_is_not_a_front():
    sst = 15.0 + 0.05 * km_east(lon2)  # 0.05 °C/km, a third of the threshold
    assert run(sst).lines == []


def test_sensor_bias_seam_is_not_a_front():
    # Same water seen by two sensors 1 °C apart (extreme): a straight seam at the source edge.
    east = lon2 > G.lon[75]
    sst = np.full(lon2.shape, 15.0) + np.where(east, 1.0, 0.0)
    source = np.where(east, SOURCE_CODE["n20"], GOES).astype(np.int8)
    assert run(sst, source=source).lines == []
    # The same step from one sensor at one time *is* reported, so the test above means something.
    assert run(sst).lines


def test_time_seam_is_not_a_front_but_a_small_time_step_is_ignored():
    north = lat2 > G.lat[75]
    sst = np.full(lon2.shape, 15.0) + np.where(north, 1.0, 0.0)  # afternoon warming vs. night
    assert run(sst, hours=np.where(north, 20.0, 8.0)).lines == []  # 12 h apart → seam
    assert run(sst, hours=np.where(north, 10.0, 8.0)).lines  # 2 h apart → a real step


def test_cloud_hole_edges_are_not_fronts():
    sst = np.full(lon2.shape, 15.0)
    hole = (np.hypot(lon2 - G.lon[75], lat2 - G.lat[75]) < 0.4) | (lon2 < G.lon[20])
    sst[hole] = np.nan
    # Cloud-edge pixels read cold (partly cloudy); the eroded ring must swallow them.
    edge = np.isfinite(sst) & ~np.isfinite(
        np.pad(sst, 1, constant_values=np.nan)[1:-1, 2:] + np.pad(sst, 1)[1:-1, :-2]
    )
    sst[edge] -= 1.0
    assert run(sst).lines == []


def test_coastline_is_not_a_front():
    sea = lon2 < G.lon[100]
    sst = np.where(sea, 15.0, 25.0)  # land/bay pixels with bogus values
    assert run(sst, sea=sea).lines == []


def test_short_fronts_are_dropped():
    sst = np.full(lon2.shape, 15.0)
    blob = np.hypot(km_east(lon2), (lat2 - G.lat[75]) * 111.195)
    sst += 1.0 / (1 + np.exp((blob - 2.0) / 0.5))  # tiny 2 km warm spot: < 10 km of front
    assert run(sst).lines == []


def test_smooth_masked_ignores_gaps():
    f = np.full((20, 20), 10.0)
    v = np.ones_like(f, bool)
    v[:, :10] = False
    f[:, :10] = -999.0
    out, w = smooth_masked(f, v, (2.0, 2.0))
    assert np.allclose(out[:, 10:], 10.0)
    assert w[5, 10] == pytest.approx(0.5, abs=0.1)


def test_trace_lines_shapes():
    m = np.zeros((9, 9), bool)
    m[4, 1:8] = True  # horizontal line
    assert [len(p) for p in trace_lines(m)] == [7]
    m[1:4, 4] = True  # T junction → three arms
    assert sorted(len(p) for p in trace_lines(m)) == [4, 4, 4]
    ring = np.zeros((7, 7), bool)
    ring[1, 1:6] = ring[5, 1:6] = ring[1:6, 1] = ring[1:6, 5] = True
    (loop,) = trace_lines(ring)
    assert (loop[0] == loop[-1]).all() and len(loop) == 17
    stair = np.zeros((6, 6), bool)
    for k in range(5):  # staircase: (k,k), (k,k+1)
        stair[k, k] = stair[k, k + 1] = True
    assert len(trace_lines(stair)) == 1


def test_simplify_keeps_corners_drops_collinear():
    xy = np.array([[0, 0], [1, 0], [2, 0], [2, 1], [2, 2]], float)
    assert simplify(xy, 0.1).tolist() == [[0, 0], [2, 0], [2, 2]]


def test_isotherms_follow_a_linear_field():
    sst_c = (60.0 - 32) / 1.8 + km_east(lon2) * 0.02  # ~0.036 °F/km eastward
    feats = isotherms(sst_c, G, step_f=0.5)
    temps = [f["properties"]["temp_f"] for f in feats]
    assert temps == sorted(temps) and all(abs(t * 2 - round(t * 2)) < 1e-9 for t in temps)
    f60 = next(f for f in feats if f["properties"]["temp_f"] == 60.0)
    assert f60["properties"]["major"]
    lons = [c[0] for line in f60["geometry"]["coordinates"] for c in line]
    assert np.allclose(lons, G.lon[75], atol=0.011)
    assert not next(f for f in feats if f["properties"]["temp_f"] == 60.5)["properties"]["major"]


# --- Gradient composite (pipeline default) -------------------------------------------------------

T0 = np.datetime64("2025-08-14T00:00:00")


def scene(src, hour, sst):
    from tunatemp.composite import Scene

    return Scene(src, T0 + np.timedelta64(hour, "h"), sst)


def run_scenes(scenes, sea=SEA, pref=None):
    from tunatemp.fronts import detect_fronts_scenes

    return detect_fronts_scenes(scenes, T0, T0 + np.timedelta64(24, "h"), sea, G, P, pref)


def test_gradient_composite_ignores_sensor_bias_seam():
    # West half seen by GOES, east half by VIIRS 1 °C warmer: composite SST has a step, but each
    # scene alone is flat, so no front.
    west = lon2 < G.lon[75]
    goes = np.where(west, 15.0, np.nan)
    viirs = np.where(~west, 16.0, np.nan)
    assert run_scenes([scene("goes18", 10, goes), scene("n20", 12, viirs)]).lines == []


def test_gradient_composite_ignores_time_seam_along_a_cloud_edge():
    north = lat2 > G.lat[75]
    night = np.full(lon2.shape, 15.0)
    afternoon = np.where(north, 16.0, np.nan)  # day warming, south half clouded over
    assert run_scenes([scene("goes18", 8, night), scene("goes18", 20, afternoon)]).lines == []


def test_gradient_composite_keeps_a_front_seen_in_an_older_scene():
    # The front sits under cloud in the newest scene; the older pass saw it.
    front = step(km_east(lon2))
    newest = np.where(lat2 > G.lat[100], 15.0, np.nan)  # clear only in the far north, flat
    r = run_scenes([scene("n21", 9, front), scene("goes18", 20, newest)])
    lats = np.array([c[1] for f in r.lines for c in f["geometry"]["coordinates"]])
    assert r.lines and lats.max() < G.lat[100] + 0.1  # where only the old pass saw it (± edge)
    lons = np.array([c[0] for f in r.lines for c in f["geometry"]["coordinates"]])
    assert np.all(np.abs(lons - G.lon[75]) < 0.03)


def test_gradient_composite_newest_scene_wins_when_front_moved():
    old = step(km_east(lon2) + 20.0)  # front 20 km east of centre
    new = step(km_east(lon2))  # now at the centre
    r = run_scenes([scene("goes18", 5, old), scene("goes18", 15, new)])
    lons = np.array([c[0] for f in r.lines for c in f["geometry"]["coordinates"]])
    assert np.all(np.abs(lons - G.lon[75]) < 0.03)
