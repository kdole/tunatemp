import numpy as np

from tunatemp.layers import latest_clear, stats


def test_latest_clear_takes_newest_valid_sample_per_pixel():
    times = np.array(["2026-12-03T10", "2026-12-03T11", "2026-12-03T12"], dtype="datetime64[ns]")
    nan = np.nan
    sst = np.array(
        [
            [[1.0, 1.0, nan]],
            [[2.0, nan, nan]],
            [[nan, nan, nan]],
        ]
    )
    vals, t = latest_clear(sst, times)
    assert vals[0, 0] == 2.0 and t[0, 0] == times[1]
    assert vals[0, 1] == 1.0 and t[0, 1] == times[0]
    assert np.isnan(vals[0, 2]) and np.isnat(t[0, 2])


def test_stats_over_sea_only():
    v = np.array([[10.0, np.nan], [20.0, 99.0]])
    sea = np.array([[True, True], [True, False]])
    s = stats(v, sea)
    assert s["clear_frac"] == round(2 / 3, 3)
    assert 10 <= s["range"][0] < s["range"][1] <= 20
    assert stats(v, None) == {}
