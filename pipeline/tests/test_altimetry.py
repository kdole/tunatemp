import sys
import types
from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from tunatemp.config import load_config
from tunatemp.grid import display_grid
from tunatemp.layers import Context, Layer, Vector, altimetry, chl_gapfree


def fake_cmems(monkeypatch, ds):
    mod = types.ModuleType("copernicusmarine")
    mod.open_dataset = lambda **kw: ds
    monkeypatch.setitem(sys.modules, "copernicusmarine", mod)


def synthetic(cfg):
    b = cfg.bbox
    lat = np.arange(b.lat_max - 0.0625, b.lat_min, -0.125)  # descending, like some products
    lon = np.arange(b.lon_min + 0.0625, b.lon_max, 0.125)
    times = pd.to_datetime(["2026-12-03", "2026-12-04", "2026-12-05"])
    la, lo = np.meshgrid(lat, lon, indexing="ij")
    # +0.2 m everywhere (seasonal) plus a 10 cm high at 38N 125W.
    sla = 0.2 + 0.1 * np.exp(-((la - 38) ** 2 + (lo + 125) ** 2) / 0.3)
    stack = np.stack([sla] * 3)
    ds = xr.Dataset(
        {
            "sla": (("time", "latitude", "longitude"), stack),
            "ugos": (("time", "latitude", "longitude"), np.full_like(stack, 0.1)),
            "vgos": (("time", "latitude", "longitude"), np.zeros_like(stack)),
        },
        coords={"time": times, "latitude": lat, "longitude": lon},
    )
    return ds


def test_altimetry_removes_regional_mean_and_picks_day(monkeypatch):
    cfg = load_config()
    fake_cmems(monkeypatch, synthetic(cfg))
    grid = display_grid(cfg)
    at = datetime(2026, 12, 4, 5, tzinfo=UTC)
    out = altimetry(Context(cfg=cfg, at=at, grid=grid, sea=None))
    anom = next(o for o in out if isinstance(o, Layer))
    arrows = next(o for o in out if isinstance(o, Vector))
    assert anom.name == "ssh_anom" and arrows.name == "ssh_currents"
    assert anom.meta["data_date"] == "2026-12-04"  # not the day after the run
    assert 0.2 < anom.meta["sla_regional_mean_m"] < 0.25
    v = anom.values[np.isfinite(anom.values)]
    assert abs(v.mean()) < 0.01  # centred on zero
    assert v.max() > 0.07  # the eddy high survives
    f = arrows.geojson["features"]
    assert f and all(x["properties"]["dir_deg"] == 90 for x in f)  # eastward
    assert {x["properties"]["z"] for x in f} == {1, 2}


def test_altimetry_skips_a_day_listed_before_its_data(monkeypatch):
    cfg = load_config()
    ds = synthetic(cfg)
    ds["sla"][-1] = np.nan
    fake_cmems(monkeypatch, ds)
    at = datetime(2026, 12, 5, 5, tzinfo=UTC)
    out = altimetry(Context(cfg=cfg, at=at, grid=display_grid(cfg), sea=None))
    assert {o.meta["data_date"] for o in out} == {"2026-12-04"}


def synthetic_chl(cfg):
    b = cfg.bbox
    lat = np.arange(b.lat_min, b.lat_max, 0.1)
    lon = np.arange(b.lon_min, b.lon_max, 0.1)
    times = pd.to_datetime(["2026-12-12", "2026-12-13", "2026-12-14"])
    chl = np.full((3, lat.size, lon.size), 0.5)
    flags = np.zeros(chl.shape)
    flags[1, :, :10] = 2  # the west was filled by interpolation on 12-13, observed on 12-12
    dims = ("time", "latitude", "longitude")
    return xr.Dataset(
        {"CHL": (dims, chl), "flags": (dims, flags)},
        coords={"time": times, "latitude": lat, "longitude": lon},
    )


@pytest.mark.parametrize("filled_rows", [0, 5])  # nothing yet, or only partly written
def test_chlorophyll_skips_a_day_listed_before_its_data(monkeypatch, filled_rows):
    cfg = load_config()
    ds = synthetic_chl(cfg)
    ds["CHL"][-1, filled_rows:] = np.nan
    fake_cmems(monkeypatch, ds)
    at = datetime(2026, 12, 16, 4, tzinfo=UTC)
    chl, age = chl_gapfree(Context(cfg=cfg, at=at, grid=display_grid(cfg), sea=None))
    assert chl.meta["data_date"] == age.meta["data_date"] == "2026-12-13"
    assert np.isfinite(chl.values).mean() > 0.9
    # Days count back from 12-13, not from the empty day.
    assert set(np.unique(age.values[np.isfinite(age.values)])) == {0.0, 1.0}


def test_chlorophyll_fails_when_every_day_is_empty(monkeypatch):
    cfg = load_config()
    ds = synthetic_chl(cfg)
    ds["CHL"][:] = np.nan
    fake_cmems(monkeypatch, ds)
    at = datetime(2026, 12, 16, 4, tzinfo=UTC)
    with pytest.raises(RuntimeError, match="no valid cell"):
        chl_gapfree(Context(cfg=cfg, at=at, grid=display_grid(cfg), sea=None))
