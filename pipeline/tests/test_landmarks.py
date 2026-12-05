import math

import numpy as np

from tunatemp.landmarks import (
    M_PER_FATHOM,
    _buoy_name,
    depth_at,
    depth_contours,
    ndbc_buoys,
    seafloor_feature,
    shallowest_near,
)

# 15″ grid, ~0.6° square around 37.5 N; a 1000 m deep floor with a seamount rising to 50 m.
D = 1 / 240
LON = np.round(-123.8 + D * np.arange(150), 6)
LAT = np.round(37.2 + D * np.arange(150), 6)
X, Y = np.meshgrid(LON, LAT)
PEAK = (LON[90], LAT[60])
KM_X = (X - PEAK[0]) * 111.32 * math.cos(math.radians(37.45))
KM_Y = (Y - PEAK[1]) * 110.57
R_KM = np.hypot(KM_X, KM_Y)
ELEV = -1000 + 950 * np.exp(-((R_KM / 6.0) ** 2))


def test_shallowest_near_finds_the_top():
    # Gazetteer position 3 km off the top.
    x0, y0 = PEAK[0] + 3 / (111.32 * math.cos(math.radians(37.45))), PEAK[1]
    x, y, d = shallowest_near(ELEV, LON, LAT, x0, y0, 5.0)
    assert (x, y) == (float(PEAK[0]), float(PEAK[1]))
    assert abs(d - 50) < 1


def test_shallowest_near_stays_within_radius():
    # 10 km away with a 3 km radius: the top is out of reach, so the best is the near rim.
    x0 = PEAK[0] + 10 / (111.32 * math.cos(math.radians(37.45)))
    x, _, d = shallowest_near(ELEV, LON, LAT, x0, PEAK[1], 3.0)
    assert x < x0 and d > 50 + 100


def test_shallowest_near_ignores_land():
    elev = ELEV.copy()
    elev[60, 95] = 30.0  # an island 0.02° east of the top
    _, _, d = shallowest_near(elev, LON, LAT, PEAK[0], PEAK[1], 5.0)
    assert abs(d - 50) < 1


def test_depth_contours_ring_the_seamount_at_the_right_radius():
    fm = 200  # 365.8 m
    feats = depth_contours(ELEV, LON, LAT, [100, fm, 1000], major_fm={100})
    by = {f["properties"]["depth_fm"]: f for f in feats}
    assert set(by) == {100, fm}  # 1000 fm (1829 m) is deeper than the floor
    assert by[100]["properties"]["major"] and not by[fm]["properties"]["major"]
    assert by[fm]["properties"]["depth_m"] == round(fm * M_PER_FATHOM, 1)
    # Expected radius where -1000 + 950 exp(-(r/6)²) = -365.8 m.
    r_expect = 6.0 * math.sqrt(-math.log((1000 - fm * M_PER_FATHOM) / 950))
    (line,) = by[fm]["geometry"]["coordinates"]
    pts = np.asarray(line)
    r = np.hypot(
        (pts[:, 0] - PEAK[0]) * 111.32 * math.cos(math.radians(37.45)),
        (pts[:, 1] - PEAK[1]) * 110.57,
    )
    assert np.all(np.abs(r - r_expect) < 0.6)  # within ~1 cell (smoothing, simplification)
    assert pts[0].tolist() == pts[-1].tolist()  # closed ring


def test_depth_contours_drop_specks():
    elev = np.full(ELEV.shape, -1000.0)
    elev[20, 20] = -100.0  # one-cell pinnacle: a ~1 km ring at most
    assert depth_contours(elev, LON, LAT, [200], smooth_cells=0) == []


def test_depth_at():
    assert abs(depth_at(ELEV, LON, LAT, PEAK[0], PEAK[1]) - 50) < 1
    assert math.isnan(depth_at(ELEV, LON, LAT, -130.0, 37.5))
    elev = ELEV.copy()
    elev[0, 0] = 10.0
    assert math.isnan(depth_at(elev, LON, LAT, LON[0], LAT[0]))


def test_seafloor_feature_snaps_peaks_not_canyons():
    item = {"name": "Test", "kind": "seamount", "lon": PEAK[0] + 0.02, "lat": PEAK[1] + 0.01}
    f = seafloor_feature(item, ELEV, LON, LAT, snap_km=5)
    assert f["geometry"]["coordinates"] == [round(float(PEAK[0]), 4), round(float(PEAK[1]), 4)]
    assert f["properties"]["depth_m"] == 50
    canyon = {**item, "kind": "canyon"}
    f = seafloor_feature(canyon, ELEV, LON, LAT, snap_km=5)
    assert f["geometry"]["coordinates"] == [round(item["lon"], 4), round(item["lat"], 4)]
    assert "depth_m" not in f["properties"]
    fixed = {**item, "snap_km": 0}
    assert "depth_m" not in seafloor_feature(fixed, ELEV, LON, LAT, snap_km=5)["properties"]


STATIONS = """<?xml version="1.0"?><stations>
<station id="46026" lat="37.75" lon="-122.838" name="SAN FRANCISCO - 18NM West of San Francisco, CA"
 owner="NDBC" type="buoy" met="y" currents="n"/>
<station id="1801589" lat="37.356" lon="-122.881" name="SD 1073" owner="NDBC" type="usv" met="n"/>
<station id="46012" lat="37.356" lon="-122.881" name="HALF MOON BAY - 24NM SSW of San Francisco, CA"
 owner="NDBC" type="usv" met="y"/>
<station id="46214" lat="37.944" lon="-123.466" name="Point Reyes, CA (029)" owner="SCRIPPS"
 type="buoy" met="y"/>
<station id="ftpc1" lat="37.806" lon="-122.466" name="9414290 - San Francisco, CA" owner="NOS"
 type="fixed" met="y"/>
<station id="51001" lat="24.4" lon="-162" name="NW Hawaii" owner="NDBC" type="buoy" met="y"/>
</stations>"""


def test_ndbc_buoys_filters_type_bbox_and_duplicates():
    b = ndbc_buoys(STATIONS, [-126.55, 36.2, -121.7, 40.35])
    assert [s["id"] for s in b] == ["46012", "46026", "46214"]
    assert b[1]["name"] == "San Francisco" and b[1]["met"]


def test_buoy_name():
    assert _buoy_name("BODEGA BAY - 48NM NW of San Francisco, CA") == "Bodega Bay"
    assert _buoy_name("Point Reyes, CA (029)") == "Point Reyes"
    assert _buoy_name("MBM1") == "MBM1"
