import numpy as np

from tunatemp.layers import stats


def test_stats_over_sea_only():
    v = np.array([[10.0, np.nan], [20.0, 99.0]])
    sea = np.array([[True, True], [True, False]])
    s = stats(v, sea)
    assert s["clear_frac"] == round(2 / 3, 3)
    assert 10 <= s["range"][0] < s["range"][1] <= 20
    assert stats(v, None) == {}


def test_days_since_observed():
    import numpy as np

    from tunatemp.layers import CHL_FLAG_INTERPOLATED as I
    from tunatemp.layers import days_since_observed

    # 12-03 missing from the product
    days = np.array(["2026-12-01", "2026-12-02", "2026-12-04"], dtype="datetime64[ns]")
    flags = np.zeros((3, 1, 5))
    flags[:, 0, 1] = [0, 0, I]  # last seen 12-02 → 2 days
    flags[:, 0, 2] = [0, I, I]  # 12-01 → 3 days
    flags[:, 0, 3] = [I, I, I]  # never
    flags[:, 0, 4] = [np.nan, np.nan, 1 | I]  # NaN = no flags = observed (12-02 → 2)
    flags[2, 0, 0] = 4  # other bits don't count as filled
    out = days_since_observed(flags, days, lookback_days=7)
    assert out.tolist() == [[0, 2, 3, 8, 2]]
    # A short lookback drops older observations.
    assert days_since_observed(flags, days, lookback_days=2).tolist() == [[0, 2, 3, 3, 2]]
