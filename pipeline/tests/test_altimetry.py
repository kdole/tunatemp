import sys
import types
from datetime import UTC, datetime

import numpy as np
import pandas as pd
import xarray as xr

from tunatemp.config import load_config
from tunatemp.grid import display_grid
from tunatemp.layers import Context, Layer, Vector, altimetry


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
