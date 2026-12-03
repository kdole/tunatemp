"""GOES-18 ACSPO L3C hourly SST (ERDDAP `goes_west`, ADR-011) as composite scenes."""

from __future__ import annotations

from datetime import datetime

import numpy as np

from tunatemp.composite import Scene
from tunatemp.config import Config
from tunatemp.grid import LonLatGrid, to_lonlat_grid

SERVER = "https://coastwatch.pfeg.noaa.gov/erddap"
DATASET = "goes_west"  # lat descending, lon −180..180, 0.02° on the ACSPO grid


def _iso(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_scenes(cfg: Config, start: datetime, end: datetime, g: LonLatGrid) -> list[Scene]:
    """Hourly scenes with `start < time <= end`: quality ≥ `composite.quality_level_min`,
    `sses_bias` subtracted, on the analysis grid. Scenes with no clear pixel are dropped."""
    from tunatemp.sources import erddap

    q_min = int(cfg["composite"]["quality_level_min"])
    info = erddap.fetch_info(SERVER, DATASET)
    ds = erddap.fetch_subset(
        info,
        ["sea_surface_temperature", "quality_level", "sses_bias"],
        cfg.bbox,
        time=(_iso(start), _iso(end)),
    )
    # Keep (start, end]; ERDDAP snaps range ends to the nearest timestep, so filter both ends.
    t0, t1 = np.datetime64(_iso(start)[:-1]), np.datetime64(_iso(end)[:-1])
    ds = ds.sel(time=(ds.time.values > t0) & (ds.time.values <= t1))
    sst = (ds.sea_surface_temperature - ds.sses_bias.fillna(0.0)).where(ds.quality_level >= q_min)
    stack = to_lonlat_grid(sst, g)
    return [
        Scene("goes18", np.datetime64(t, "s"), stack[i])
        for i, t in enumerate(ds.time.values)
        if np.isfinite(stack[i]).any()
    ]
