import numpy as np
import pytest

from tunatemp.composite import NO_SOURCE, SOURCE_CODE, Scene, composite

nan = np.nan
T0 = np.datetime64("2025-08-17T00:00:00")


def h(n):
    return T0 + np.timedelta64(n, "h")


def sc(src, hour, vals):
    return Scene(src, h(hour), np.array([vals], float))


def test_newest_clear_wins_and_records_time_and_source():
    scenes = [
        sc("goes18", 1, [10, 10, nan, nan]),
        sc("n20", 2, [20, nan, nan, nan]),
        sc("goes18", 3, [nan, 30, nan, nan]),
        sc("n21", 30, [99, 99, 99, 99]),  # after the window end: ignored
        sc("goes18", 0, [5, 5, 5, nan]),  # at the window start (exclusive): ignored
    ]
    c = composite(scenes, h(0), h(24))
    assert c.sst[0, :2].tolist() == [20, 30] and np.isnan(c.sst[0, 2:]).all()
    assert c.source[0].tolist() == [SOURCE_CODE["n20"], SOURCE_CODE["goes18"], NO_SOURCE, NO_SOURCE]
    assert c.time[0, 0] == h(2) and np.isnat(c.time[0, 2])
    assert c.age_h(h(24))[0, :2].tolist() == [22, 21]
    assert c.scenes == {"goes18": 2, "n20": 1}
    assert c.newest["goes18"] == h(3)


def test_input_order_does_not_matter():
    a = sc("goes18", 5, [1, nan])
    b = sc("goes18", 7, [2, 3])
    assert composite([b, a], h(0), h(24)).sst.tolist() == [[2, 3]]


def test_polar_preference_beats_slightly_newer_goes():
    scenes = [sc("n20", 10, [20, 20]), sc("goes18", 11, [11, nan]), sc("goes18", 14, [nan, 14])]
    c = composite(scenes, h(0), h(24), preference_h={"n20": 2.0})
    assert c.sst.tolist() == [[20, 14]]


def test_empty_window_raises_and_unknown_source_rejected():
    with pytest.raises(ValueError):
        composite([sc("goes18", 30, [1])], h(0), h(24))
    with pytest.raises(ValueError):
        Scene("snpp", T0, np.zeros((1, 1)))
