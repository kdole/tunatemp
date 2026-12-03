import numpy as np

from tunatemp.config import load_config
from tunatemp.geo import excluded_water, in_polygons


def test_in_polygons_square():
    lon = np.array([0.5, 1.5, 2.5])
    lat = np.array([0.5, 1.5])
    m = in_polygons(lon, lat, [[[0, 0], [2, 0], [2, 2], [0, 2]]])
    assert m.shape == (2, 3)
    assert m.tolist() == [[True, True, False], [True, True, False]]


def test_sf_bay_excluded_but_outer_coast_kept():
    cfg = load_config()
    points = {
        # inside the Bay / Delta → excluded
        "Central Bay": (-122.38, 37.80, True),
        "South Bay": (-122.15, 37.55, True),
        "San Pablo Bay": (-122.40, 38.05, True),
        "San Pablo Bay (west)": (-122.50, 38.06, True),
        "Richardson Bay": (-122.49, 37.88, True),
        # outer coast and fishing grounds → kept
        "Pillar Point": (-122.4836, 37.5012, False),
        "Ocean Beach": (-122.51, 37.76, False),
        "Muir Beach": (-122.58, 37.86, False),
        "Stinson Beach": (-122.64, 37.90, False),
        "Pacifica": (-122.50, 37.63, False),
        "Gulf of the Farallones": (-122.80, 37.70, False),
        "Monterey Bay": (-121.95, 36.85, False),
    }
    for name, (lon, lat, expected) in points.items():
        got = bool(excluded_water(np.array([lon]), np.array([lat]), cfg)[0, 0])
        assert got == expected, name
