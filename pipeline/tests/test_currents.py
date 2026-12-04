import numpy as np

from tunatemp.currents import CurrentParams, arrow_features, qc, qc_hour, thin_level, tidal_mean

P = CurrentParams()


def uniform(h=10, w=12, u=0.2, v=0.1):
    return np.full((h, w), u), np.full((h, w), v)


def test_qc_keeps_smooth_field():
    u, v = uniform()
    assert qc_hour(u, v, P).all()


def test_qc_drops_spike_but_not_its_neighbours():
    u, v = uniform()
    u[5, 6] = -0.6  # 0.8 m/s off the neighbours' median, under the speed cap
    keep = qc_hour(u, v, P)
    assert not keep[5, 6]
    assert keep.sum() == u.size - 1


def test_qc_drops_too_fast():
    u, v = uniform()
    u[2:5, 2:5] = 2.0  # a fast patch: consistent with itself but over the cap
    keep = qc_hour(u, v, P)
    assert not keep[2:5, 2:5].any()
    assert keep[8, 10]


def test_qc_drops_isolated_cells():
    u, v = np.full((6, 6), np.nan), np.full((6, 6), np.nan)
    u[1, 1], v[1, 1] = 0.3, 0.0  # alone
    u[4, 3:6], v[4, 3:6] = 0.3, 0.0  # a row of 3: ends have 1 neighbour, middle 2
    keep = qc_hour(u, v, P)
    assert not keep[1, 1]
    assert keep[4, 4] and not keep[4, 3] and not keep[4, 5]


def test_qc_keeps_a_real_shear_line():
    # Two flows meeting at a front: every cell agrees with most of its neighbours.
    u, v = uniform(u=0.3, v=0.0)
    u[:, 6:] = -0.1
    assert qc_hour(u, v, P).all()


def test_qc_over_time_sets_rejected_to_nan():
    u = np.stack([uniform()[0]] * 3)
    v = np.stack([uniform()[1]] * 3)
    u[1, 4, 4] = 1.2
    qu, qv = qc(u, v, P)
    assert np.isnan(qu[1, 4, 4]) and np.isnan(qv[1, 4, 4])
    assert np.isfinite(qu[0]).all()


def test_tidal_mean_removes_a_semidiurnal_tide():
    t = np.arange(25.0)
    tide = 0.4 * np.cos(2 * np.pi * t / 12.42)
    u = (0.1 + tide)[:, None, None] * np.ones((25, 2, 2))
    v = np.zeros_like(u)
    mu, mv, n = tidal_mean(u, v, 18)
    assert np.allclose(mu, 0.1, atol=0.02)
    assert (n == 25).all()


def test_tidal_mean_needs_min_hours():
    u = np.full((25, 1, 2), 0.2)
    v = np.zeros_like(u)
    u[:10, 0, 1] = np.nan  # 15 hours only
    mu, _, n = tidal_mean(u, v, 18)
    assert np.isclose(mu[0, 0], 0.2) and np.isnan(mu[0, 1])
    assert n.tolist() == [[25, 15]]


def test_thin_level():
    lvl = thin_level((5, 5))
    assert lvl[0, 0] == 2 and lvl[4, 4] == 2
    assert lvl[2, 0] == 1 and lvl[2, 2] == 1
    assert lvl[1, 0] == 0 and lvl[0, 1] == 0


def test_arrow_features_direction_and_props():
    lon = np.array([-123.0, -122.9])
    lat = np.array([37.0, 37.1])
    u = np.array([[0.0, 0.5], [np.nan, -0.3]])
    v = np.array([[0.4, 0.0], [np.nan, 0.0]])
    f = arrow_features(lon, lat, u, v, hours=np.full((2, 2), 25))
    assert len(f) == 3
    by_pos = {tuple(x["geometry"]["coordinates"]): x["properties"] for x in f}
    assert by_pos[(-123.0, 37.0)] == {"speed_m_s": 0.4, "dir_deg": 0, "z": 2, "hours": 25}
    assert by_pos[(-122.9, 37.0)]["dir_deg"] == 90  # eastward
    assert by_pos[(-122.9, 37.1)]["dir_deg"] == 270  # westward


def test_thin_level_coarser_grid_shifts_up():
    lvl = thin_level((5, 5), coarser=1)
    assert lvl[0, 0] == 2 and lvl[0, 2] == 2 and lvl[2, 2] == 2  # every 2nd cell
    assert lvl[1, 1] == 1 and lvl[0, 1] == 1  # the rest
    assert lvl.min() == 1
