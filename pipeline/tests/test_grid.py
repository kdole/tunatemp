import numpy as np
import pytest
import xarray as xr

from tunatemp.config import load_config
from tunatemp.grid import analysis_grid, display_grid, inv_merc_y, merc_y, regrid

CFG = load_config()


def test_merc_roundtrip():
    lat = np.array([-60.0, 0.0, 36.2, 40.35, 85.0])
    assert np.allclose(inv_merc_y(merc_y(lat)), lat)
    assert merc_y(0.0) == pytest.approx(0.0, abs=1e-6)


def test_analysis_grid_matches_acspo_centres():
    g = analysis_grid(CFG)
    # goes_west over this bbox: lon -126.55 … -121.71, lat 36.21 … 40.35 (odd hundredths)
    assert g.lon[0] == pytest.approx(-126.55) and g.lon[-1] == pytest.approx(-121.71)
    assert g.lat[0] == pytest.approx(36.21) and g.lat[-1] == pytest.approx(40.35)
    assert np.allclose(np.diff(g.lon), 0.02) and np.allclose(np.diff(g.lat), 0.02)


def test_display_grid_rows_even_in_mercator_north_first():
    g = display_grid(CFG)
    b = CFG.bbox
    assert (g.width, g.height) == (485, 415)
    assert np.all(np.diff(g.lat) < 0)  # north → south
    assert np.allclose(np.diff(merc_y(g.lat)), np.diff(merc_y(g.lat))[0])
    assert b.lat_min < g.lat[-1] and g.lat[0] < b.lat_max
    assert b.lon_min < g.lon[0] and g.lon[-1] < b.lon_max
    e = g.row_edges_y
    assert inv_merc_y(e[0]) == pytest.approx(b.lat_max) and inv_merc_y(e[-1]) == pytest.approx(
        b.lat_min
    )


def _field(lon, lat, f, lat_desc=False):
    lat = lat[::-1] if lat_desc else lat
    lo, la = np.meshgrid(lon, lat)
    return xr.DataArray(f(lo, la), coords={"lat": lat, "lon": lon}, dims=("lat", "lon"))


def test_regrid_nearest_picks_source_cells_and_handles_descending_lat():
    lon = np.arange(0.01, 1.0, 0.02)
    lat = np.arange(0.01, 1.0, 0.02)
    da = _field(lon, lat, lambda x, y: np.round(x * 100) + 1000 * np.round(y * 100), lat_desc=True)
    tl = np.array([0.012, 0.5, 0.988])
    ty = np.array([0.988, 0.3, 0.012])
    out = regrid(da, tl, ty, "nearest")
    assert out.shape == (3, 3)
    assert out[0, 0] == 1 + 1000 * 99 and out[2, 2] == 99 + 1000 * 1
    # targets more than ~half a cell outside the source are blank, not smeared
    out = regrid(da, np.array([0.5, 1.2]), np.array([0.5, -0.3]), "nearest")
    assert np.isfinite(out[0, 0]) and np.isnan(out[0, 1]) and np.isnan(out[1, 0])


def test_regrid_linear_exact_for_plane_and_falls_back_to_nearest_at_gaps():
    lon = np.arange(0.0, 1.01, 0.1)
    lat = np.arange(0.0, 1.01, 0.1)
    da = _field(lon, lat, lambda x, y: 2 * x + 3 * y)
    tl, ty = np.array([0.27, 0.55]), np.array([0.17, 0.85])
    out = regrid(da, tl, ty, "linear")
    assert np.allclose(out, 2 * tl[None, :] + 3 * ty[:, None])
    gap = da.copy()
    gap[2, 2] = np.nan  # (lat 0.2, lon 0.2): the bilinear cell around (0.27, 0.17) loses a corner
    out = regrid(gap, tl, ty, "linear")
    assert out[0, 0] == pytest.approx(2 * 0.3 + 3 * 0.2)  # nearest source cell (0.3, 0.2)
    assert np.isfinite(out).all()
