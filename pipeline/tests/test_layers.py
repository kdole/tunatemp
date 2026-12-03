import numpy as np

from tunatemp.layers import stats


def test_stats_over_sea_only():
    v = np.array([[10.0, np.nan], [20.0, 99.0]])
    sea = np.array([[True, True], [True, False]])
    s = stats(v, sea)
    assert s["clear_frac"] == round(2 / 3, 3)
    assert 10 <= s["range"][0] < s["range"][1] <= 20
    assert stats(v, None) == {}
