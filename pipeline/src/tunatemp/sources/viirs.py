"""VIIRS ACSPO L3U per-pass SST from NOAA-20 and NOAA-21 (PO.DAAC via earthaccess) as composite
scenes. Granules are global 10-minute files of ~3 MB; we download each whole (lazy remote reads
took ~5 s per granule, parallel downloads are faster) and keep the bbox. SST is in kelvin; lat
is descending; the grid is the same 0.02° ACSPO grid as GOES L3C (data-sources.md)."""

from __future__ import annotations

import tempfile
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np
import xarray as xr

from tunatemp.composite import Scene
from tunatemp.config import Config
from tunatemp.grid import LonLatGrid, to_lonlat_grid
from tunatemp.util import describe_error, log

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


def split_downloads(results: list) -> tuple[list, list[BaseException]]:
    """earthaccess.download with pqdm `exception_behaviour="ignore"` → (paths, exceptions)."""
    paths = [r for r in results if not isinstance(r, BaseException)]
    return paths, [r for r in results if isinstance(r, BaseException)]


def granule_time(granule) -> np.datetime64:
    """Start time from the catalogue (the scene cache's key, known before downloading)."""
    begin = granule["umm"]["TemporalExtent"]["RangeDateTime"]["BeginningDateTime"]
    return np.datetime64(begin.replace("Z", "")[:19], "s")


@dataclass(frozen=True)
class Granule:
    source: str  # platform: n20 / n21
    key_time: np.datetime64  # catalogue start time (cache key)
    time: np.datetime64  # time in the file (scene time)
    sst: np.ndarray | None  # None = no clear pixel over the bbox


def fetch_granules(
    cfg: Config,
    start: datetime,
    end: datetime,
    g: LonLatGrid,
    platforms: tuple[str, ...] = ("n20", "n21"),
    skip: Callable[[str, np.datetime64], bool] = lambda plat, t: False,
) -> tuple[list[Granule], dict[str, int]]:
    """Every granule over the bbox starting in (start − 10 min, end] that `skip(platform,
    start time)` doesn't rule out (the caller skips cached ones), read onto the analysis grid.
    Also returns counts per platform for the manifest: `<p>` found, `<p>_cached` skipped,
    `<p>_failed` failed to download. Raises only if every platform with granules to download
    lost all of them."""
    import earthaccess

    earthaccess.login(strategy="environment")
    q_min = int(cfg["composite"]["quality_level_min"])
    out: list[Granule] = []
    found: dict[str, int] = {}
    all_failed: list[str] = []  # platforms with granules to fetch but no successful download
    tried = 0
    with tempfile.TemporaryDirectory() as tmp:
        for plat in platforms:
            res = _search(SHORT_NAMES[plat], cfg, start, end)
            found[plat] = len(res)
            todo = [r for r in res if not skip(plat, granule_time(r))]
            if len(todo) < len(res):
                found[f"{plat}_cached"] = len(res) - len(todo)
            if not todo:
                continue
            tried += 1
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                # "ignore": a failed granule comes back as its exception, in its place, instead
                # of aborting the rest (2026-12-04 13Z: one N20 granule answered 403 and all
                # VIIRS was lost).
                got = earthaccess.download(
                    todo,
                    f"{tmp}/{plat}",
                    show_progress=False,
                    pqdm_kwargs={"exception_behaviour": "ignore"},
                )
            for r, item in zip(todo, got, strict=True):
                if isinstance(item, BaseException):
                    continue
                t, sst = read_granule(str(item), cfg, g, q_min)
                clear = sst if np.isfinite(sst).any() else None
                out.append(Granule(plat, granule_time(r), t, clear))
            paths, failed = split_downloads(got)
            if failed:
                log(
                    f"sst: viirs {plat}: {len(failed)} of {len(todo)} granules failed to "
                    f"download, skipped (first: {describe_error(failed[0], 400)})",
                    "warning",
                )
                found[f"{plat}_failed"] = len(failed)
            if not paths:
                why = failed[0] if failed else "no files"
                all_failed.append(f"{plat}: all {len(todo)} downloads failed ({why})")
    if all_failed and len(all_failed) == tried:
        raise RuntimeError("; ".join(all_failed))
    return out, found


def fetch_scenes(
    cfg: Config, start: datetime, end: datetime, g: LonLatGrid
) -> tuple[list[Scene], dict[str, int]]:
    """Clear passes with `start < time <= end`, no cache (notebooks)."""
    t0, t1 = (np.datetime64(t.replace(tzinfo=None), "s") for t in (start, end))
    got, found = fetch_granules(cfg, start, end, g)
    keep = [x for x in got if x.sst is not None and t0 < x.time <= t1]
    return [Scene(x.source, x.time, x.sst) for x in keep], found
