"""VIIRS ACSPO L3U per-pass SST from NOAA-20 and NOAA-21 (PO.DAAC via earthaccess) as composite
scenes. Granules are global 10-minute files of ~3 MB; we download each whole (lazy remote reads
took ~5 s per granule, parallel downloads are faster) and keep the bbox. SST is in kelvin; lat
is descending; the grid is the same 0.02° ACSPO grid as GOES L3C (data-sources.md)."""

from __future__ import annotations

import tempfile
import warnings
from datetime import datetime, timedelta

import numpy as np
import xarray as xr

from tunatemp.composite import Scene
from tunatemp.config import Config
from tunatemp.grid import LonLatGrid, to_lonlat_grid

SHORT_NAMES = {
    "n20": "VIIRS_N20-STAR-L3U-v2.80",
    "n21": "N21-VIIRS-L3U-ACSPO-v2.80",  # different naming from N20; same layout
}
GRANULE_MINUTES = 10


def _search(short_name: str, cfg: Config, start: datetime, end: datetime) -> list:
    import earthaccess

    b = cfg.bbox
    return earthaccess.search_data(
        short_name=short_name,
        bounding_box=(b.lon_min, b.lat_min, b.lon_max, b.lat_max),
        temporal=(start - timedelta(minutes=GRANULE_MINUTES), end),
    )


def read_granule(
    path: str, cfg: Config, g: LonLatGrid, q_min: int
) -> tuple[np.datetime64, np.ndarray]:
    """(granule start time, SST °C on the analysis grid; NaN where not clear)."""
    b = cfg.bbox
    pad = 0.05
    with xr.open_dataset(path) as ds:
        lat = ds.lat.values
        lat_sl = (
            slice(b.lat_max + pad, b.lat_min - pad)
            if lat[0] > lat[-1]
            else slice(b.lat_min - pad, b.lat_max + pad)
        )
        sub = (
            ds[["sea_surface_temperature", "quality_level", "sses_bias"]]
            .sel(lat=lat_sl, lon=slice(b.lon_min - pad, b.lon_max + pad))
            .load()
        )
    t = np.datetime64(sub.time.values[0], "s")
    sst = (sub.sea_surface_temperature - 273.15 - sub.sses_bias.fillna(0.0)).where(
        sub.quality_level >= q_min
    )
    return t, to_lonlat_grid(sst.isel(time=0), g)


def fetch_scenes(
    cfg: Config,
    start: datetime,
    end: datetime,
    g: LonLatGrid,
    platforms: tuple[str, ...] = ("n20", "n21"),
) -> tuple[list[Scene], dict[str, int]]:
    """Clear-containing passes with `start < time <= end`; also returns granules found per
    platform (for the manifest)."""
    import earthaccess

    earthaccess.login(strategy="environment")
    q_min = int(cfg["composite"]["quality_level_min"])
    t0, t1 = (
        np.datetime64(start.replace(tzinfo=None), "s"),
        np.datetime64(end.replace(tzinfo=None), "s"),
    )
    scenes: list[Scene] = []
    found: dict[str, int] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for plat in platforms:
            res = _search(SHORT_NAMES[plat], cfg, start, end)
            found[plat] = len(res)
            if not res:
                continue
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                paths = earthaccess.download(res, f"{tmp}/{plat}", show_progress=False)
            if len(paths) != len(res):
                raise RuntimeError(f"{plat}: downloaded {len(paths)} of {len(res)} granules")
            for p in paths:
                t, sst = read_granule(str(p), cfg, g, q_min)
                if t0 < t <= t1 and np.isfinite(sst).any():
                    scenes.append(Scene(plat, t, sst))
    return scenes, found
