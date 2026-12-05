"""GOES-18 ACSPO L3C hourly SST as composite scenes (ADR-011, ADR-024).

Primary: CoastWatch ERDDAP `goes_west` (a bbox subset of every hour in one request). Fallback when
CoastWatch refuses or is down: the same product's hourly files from PO.DAAC
(`G18-ABI-L3C-ACSPO-v2.90`, via earthaccess). Those are global 0.02° grids of ~46 MB each with the
same layout as the VIIRS L3U files; on 2026-12-04 17Z the two gave identical clear pixels and
values (max difference 2e-5 °C) and the same newest hour.

Both return only the hours asked for (the caller asks for hours not yet in the scene cache), as
{hour: SST °C on the analysis grid, or None when the hour has no clear pixel}. An hour not
received (not published yet, or missing from the dataset) is left out, so the next run asks
again: the scene cache holds only what was received.
"""

from __future__ import annotations

import tempfile
import warnings
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from tunatemp.composite import Scene
from tunatemp.config import Config
from tunatemp.grid import LonLatGrid, to_lonlat_grid
from tunatemp.util import describe_error, log

SOURCE = "goes18"
SERVER = "https://coastwatch.pfeg.noaa.gov/erddap"  # upwell has no goes_west
DATASET = "goes_west"  # lat descending, lon −180..180, 0.02° on the ACSPO grid
PODAAC_SHORT_NAME = "G18-ABI-L3C-ACSPO-v2.90"

Hours = dict[np.datetime64, np.ndarray | None]


def _iso(t: datetime | np.datetime64) -> str:
    if isinstance(t, np.datetime64):
        return f"{np.datetime_as_string(np.datetime64(t, 's'))}Z"
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def hours_in(start: datetime, end: datetime) -> list[np.datetime64]:
    """Whole hours with `start < hour <= end`."""
    first = start.astimezone(UTC).replace(minute=0, second=0, microsecond=0, tzinfo=None)
    last = end.astimezone(UTC).replace(tzinfo=None)
    h = np.datetime64(first, "h") + np.timedelta64(1, "h")
    out = []
    while h <= np.datetime64(last, "s"):
        out.append(np.datetime64(h, "s"))
        h += np.timedelta64(1, "h")
    return out


def _clear_or_none(a: np.ndarray) -> np.ndarray | None:
    return a if np.isfinite(a).any() else None


def consecutive_runs(hours: list[np.datetime64]) -> list[list[np.datetime64]]:
    """Sorted hours split into runs of consecutive hours."""
    runs: list[list[np.datetime64]] = []
    for h in sorted(hours):
        if runs and h - runs[-1][-1] == np.timedelta64(1, "h"):
            runs[-1].append(h)
        else:
            runs.append([h])
    return runs


def fetch_erddap(cfg: Config, hours: list[np.datetime64], g: LonLatGrid) -> Hours:
    """`hours` from CoastWatch: one request per run of consecutive hours, so an old hour that's
    missing from the dataset (a few a month) costs a tiny request, not the whole window again."""
    from tunatemp.sources import erddap

    if not hours:
        return {}
    q_min = int(cfg["composite"]["quality_level_min"])
    info = erddap.fetch_info(SERVER, DATASET)
    newest = info.time_coverage_end
    newest64 = np.datetime64(newest.replace(tzinfo=None), "s") if newest else None
    out: Hours = {}
    for run in consecutive_runs(hours):
        if newest64 is not None and run[0] > newest64:
            continue  # not published yet
        ds = erddap.fetch_subset(
            info,
            ["sea_surface_temperature", "quality_level", "sses_bias"],
            cfg.bbox,
            time=(_iso(run[0]), _iso(run[-1])),
        )
        out |= hours_from_subset(ds, run, g, q_min)
    return out


def hours_from_subset(ds, hours: list[np.datetime64], g: LonLatGrid, q_min: int) -> Hours:
    """The asked-for `hours` that an ERDDAP `goes_west` subset holds, as {hour: SST, or None for
    no clear pixel}. Hours it doesn't hold are left out (asked again next run): ERDDAP snaps a
    range to the nearest timesteps, so the response can also hold hours not asked for."""
    want = set(hours)
    times = [np.datetime64(t, "s") for t in ds.time.values]
    keep = [i for i, t in enumerate(times) if t in want]
    sub = ds.isel(time=keep)
    sst = (sub.sea_surface_temperature - sub.sses_bias.fillna(0.0)).where(
        sub.quality_level >= q_min
    )
    stack = to_lonlat_grid(sst, g) if keep else np.empty((0, *g.shape))
    return {times[i]: _clear_or_none(stack[k]) for k, i in enumerate(keep)}


def _hour_of(granule) -> np.datetime64:
    begin = granule["umm"]["TemporalExtent"]["RangeDateTime"]["BeginningDateTime"]
    return np.datetime64(begin.replace("Z", "")[:13] + ":00:00", "s")


def fetch_podaac(cfg: Config, hours: list[np.datetime64], g: LonLatGrid, max_files: int) -> Hours:
    """`hours` from PO.DAAC, newest first, at most `max_files` downloads (46 MB each). Hours not
    in the catalogue yet are left out."""
    import earthaccess

    from tunatemp.sources import viirs

    if not hours:
        return {}
    q_min = int(cfg["composite"]["quality_level_min"])
    earthaccess.login(strategy="environment")
    b = cfg.bbox
    first, last = min(hours), max(hours)
    res = earthaccess.search_data(
        short_name=PODAAC_SHORT_NAME,
        bounding_box=(b.lon_min, b.lat_min, b.lon_max, b.lat_max),
        temporal=(_iso(first - np.timedelta64(1, "m")), _iso(last + np.timedelta64(30, "m"))),
    )
    want = set(hours)
    by_hour = {_hour_of(r): r for r in res if _hour_of(r) in want}
    todo = sorted(by_hour, reverse=True)[:max_files]
    if len(by_hour) > len(todo):
        log(f"sst: goes18 PO.DAAC has {len(by_hour)} missing hours; downloading newest {max_files}")
    out: Hours = {}
    failed: list[BaseException] = []
    with tempfile.TemporaryDirectory() as tmp:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            got = earthaccess.download(
                [by_hour[h] for h in todo],
                tmp,
                show_progress=False,
                pqdm_kwargs={"exception_behaviour": "ignore"},
            )
        paths, failed = viirs.split_downloads(got)
        for p in paths:
            t, sst = viirs.read_granule(str(p), cfg, g, q_min)
            Path(p).unlink(missing_ok=True)
            h = np.datetime64(t, "h").astype("datetime64[s]")
            out[h] = _clear_or_none(sst)
    if failed:
        log(
            f"sst: goes18 PO.DAAC: {len(failed)} of {len(todo)} downloads failed "
            f"(first: {describe_error(failed[0], 300)})",
            "warning",
        )
        if not out:
            raise RuntimeError(f"all {len(todo)} PO.DAAC downloads failed ({failed[0]})")
    return out


def fetch_scenes(cfg: Config, start: datetime, end: datetime, g: LonLatGrid) -> list[Scene]:
    """Clear CoastWatch hours with `start < hour <= end`, no cache (notebooks)."""
    got = fetch_erddap(cfg, hours_in(start, end), g)
    return [Scene(SOURCE, h, a) for h, a in sorted(got.items()) if a is not None]
