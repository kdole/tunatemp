"""Layer groups: each function fetches its sources and returns value-grid layers on the display
grid and/or vector layers (GeoJSON). A group function raises on failure; `run.py` turns that into
`status: missing`. Groups marked `retries_inside` retry each source themselves (so one failing
source doesn't block the others) and are called once."""

from __future__ import annotations

import time
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import numpy as np
import xarray as xr

from tunatemp import valuegrid as vg
from tunatemp.config import Config
from tunatemp.grid import DisplayGrid, analysis_grid, open_sea_mask, regrid
from tunatemp.publish import Store
from tunatemp.util import NoRetry, describe_error, log, with_retries

MUR_DATASET = "jplMURSST41"
CHL_DATASET = "cmems_obs-oc_glo_bgc-plankton_nrt_l4-gapfree-multi-4km_P1D"  # ADR-012
CHL_FLAG_INTERPOLATED = 2
SSH_DATASET = "cmems_obs-sl_glo_phy-ssh_nrt_allsat-l4-duacs-0.125deg_P1D"  # ADR-021
SSH_RES_DEG = 0.125
HFR_DATASET = "ucsdHfrW6"  # IOOS HFRNet US West Coast hourly totals, 6 km

if TYPE_CHECKING:
    from tunatemp.composite import Scene


@dataclass
class Layer:
    name: str
    values: np.ndarray  # display grid, (height, width), north first
    enc: vg.Encoding
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Vector:
    name: str
    geojson: dict[str, Any]  # FeatureCollection, lon/lat
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Context:
    cfg: Config
    at: datetime  # run time (UTC, on the hour)
    grid: DisplayGrid
    sea: np.ndarray | None  # open-sea mask on the display grid; None if it couldn't be built
    attempts: int = 3
    sleep: Callable[[float], None] = time.sleep
    store: Store | None = None  # for the scene cache; None = download everything


def _cmems() -> Any:
    """Import the Copernicus Marine toolbox with shorter HTTP limits than its defaults (60 s
    timeout × 5 retries, ~7 min before a dead host fails: 2026-12-04 18Z). Env vars are read at
    import, so set them first; values already in the environment win."""
    import os

    os.environ.setdefault("COPERNICUSMARINE_HTTPS_TIMEOUT", "20")
    os.environ.setdefault("COPERNICUSMARINE_HTTPS_RETRIES", "2")
    import copernicusmarine

    return copernicusmarine


def iso(t: datetime | np.datetime64) -> str:
    if isinstance(t, np.datetime64):
        t = datetime.fromtimestamp(t.astype("datetime64[s]").astype(int), tz=UTC)
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def stats(values: np.ndarray, sea: np.ndarray | None) -> dict[str, Any]:
    """clear_frac over open sea, and the 1st–99th percentile range there (for default colours)."""
    if sea is None or not sea.any():
        return {}
    v = values[sea]
    ok = np.isfinite(v)
    out: dict[str, Any] = {"clear_frac": round(float(ok.mean()), 3)}
    if ok.any():
        lo, hi = np.percentile(v[ok], [1, 99])
        out["range"] = [round(float(lo), 3), round(float(hi), 3)]
    return out


def _naive(t: datetime) -> np.datetime64:
    return np.datetime64(t.astimezone(UTC).replace(tzinfo=None), "s")


def sst_composite(ctx: Context) -> list[Layer | Vector]:
    """Cloud-free composites from every GOES-18 hour and every VIIRS N20/N21 pass in each window
    (`composite.windows_h`), plus their fronts and isotherms.

    Per window `w`: `sst_<w>h` (°C, newest clear pixel, sses_bias removed), `sst_<w>h_age`
    (hours), `sst_<w>h_source` (codes in `composite.SOURCES`), `fronts_<w>h` and
    `isotherms_<w>h` (GeoJSON). Each source is fetched with its own retries; the group fails only
    if no source delivered.
    """
    from tunatemp import composite as cp
    from tunatemp import fronts as fr
    from tunatemp.cache import SceneCache, id_time
    from tunatemp.sources import goes, viirs

    cfg = ctx.cfg
    windows = sorted(int(w) for w in cfg["composite"]["windows_h"])
    start = ctx.at - timedelta(hours=windows[-1])
    ag = analysis_grid(cfg)
    q_min = int(cfg["composite"]["quality_level_min"])
    t_start, at64 = _naive(start), _naive(ctx.at)
    cache = SceneCache(ctx.store, ag, q_min)
    podaac_max = int((cfg.raw.get("sources") or {}).get("goes_podaac_max_files", 24))

    scenes: list[cp.Scene] = []
    errors: dict[str, str] = {}
    notes: dict[str, str] = {}
    granules: dict[str, int] = {}
    fetch: dict[str, dict[str, Any]] = {}  # per source: scenes from cache / new, and from where

    def attempt(name: str, fn: Callable[[], Any]) -> Any:
        try:
            return with_retries(fn, attempts=ctx.attempts, sleep=ctx.sleep)
        except Exception as e:  # noqa: BLE001 — one source failing must not block the other
            errors[name] = describe_error(e, 500)
            log(f"sst: {name} failed: {errors[name]}", "warning")
            return None

    # GOES-18: cached hours, then the missing ones from CoastWatch or else PO.DAAC.
    t0 = time.monotonic()
    cached = cache.load(goes.SOURCE, t_start, at64)
    have = {id_time(i) for i in cache.ids(goes.SOURCE)}
    missing = [h for h in goes.hours_in(start, ctx.at) if h not in have]
    new: dict[np.datetime64, np.ndarray | None] = {}
    via = None
    if missing:
        got = attempt(goes.SOURCE, lambda: goes.fetch_erddap(cfg, missing, ag))
        via = "coastwatch"
        if got is None:
            first = errors.pop(goes.SOURCE)
            got = attempt(goes.SOURCE, lambda: goes.fetch_podaac(cfg, missing, ag, podaac_max))
            via = "podaac"
            if got is not None:
                notes[goes.SOURCE] = f"CoastWatch failed, used PO.DAAC: {first}"[:500]
            else:
                errors[goes.SOURCE] = f"CoastWatch: {first} | PO.DAAC: {errors[goes.SOURCE]}"[:900]
        for h, sst in sorted((got or {}).items()):
            cache.put(goes.SOURCE, h, sst)
            new[h] = sst
    fresh = [cp.Scene(goes.SOURCE, h, a) for h, a in new.items() if a is not None]
    scenes += cached + fresh
    fetch[goes.SOURCE] = {"cached": len(cached), "new": len(fresh), "missing_h": len(missing)}
    if via and new:
        fetch[goes.SOURCE]["via"] = via
    log(
        f"sst: goes18 {len(cached)} cached + {len(fresh)} new scenes with clear pixels "
        f"({len(missing)} hours not cached, {len(new)} received{f' via {via}' if via else ''}; "
        f"{time.monotonic() - t0:.0f}s)"
    )

    # VIIRS: cached granules, then new ones (cached markers include cloudy granules).
    t0 = time.monotonic()
    plats = ("n20", "n21")
    cached_v = [s for p in plats for s in cache.load(p, t_start, at64)]
    known = {p: {id_time(i) for i in cache.ids(p)} for p in plats}
    got = attempt(
        "viirs",
        lambda: viirs.fetch_granules(
            cfg, start, ctx.at, ag, plats, skip=lambda p, t: t in known[p]
        ),
    )
    fresh_v: list[cp.Scene] = []
    if got is not None:
        new_g, granules = got
        for x in new_g:
            cache.put(x.source, x.time, x.sst, key_t=x.key_time)
            if x.sst is not None and t_start < x.time <= at64:
                fresh_v.append(cp.Scene(x.source, x.time, x.sst))
    scenes += cached_v + fresh_v
    for p in plats:
        fetch[p] = {
            "cached": sum(s.source == p for s in cached_v),
            "new": sum(s.source == p for s in fresh_v),
        }
    log(
        f"sst: viirs {len(cached_v)} cached + {len(fresh_v)} new passes with clear pixels "
        f"(granules {granules}; {time.monotonic() - t0:.0f}s)"
    )
    pruned = cache.prune(t_start - np.timedelta64(24, "h"))
    if cache.store is not None:
        log(f"sst: scene cache: {cache.stored} stored, {pruned} pruned")

    # A source that failed but still has cached scenes in the window is degraded, not missing.
    for name in list(errors):
        srcs = plats if name == "viirs" else (name,)
        n = sum(fetch.get(src, {}).get("cached", 0) for src in srcs)
        if n:
            notes[name] = f"download failed, used {n} cached scenes: {errors.pop(name)}"[:600]
    if not scenes:
        raise RuntimeError(f"no SST scenes from any source: {errors or 'all scenes cloudy'}")

    try:
        sea_a = open_sea_mask(cfg, ag.lon, ag.lat)
    except Exception as e:  # noqa: BLE001
        log(
            f"sst: open-sea mask unavailable on the analysis grid ({e}); fronts use all pixels",
            "warning",
        )
        sea_a = np.ones(ag.shape, bool)
    geo = fr.GeoGrid(lon=ag.lon, lat=ag.lat)
    params = fr.FrontParams.from_config(cfg.raw)
    pref = {k: float(v) for k, v in (cfg["composite"].get("polar_preference_h") or {}).items()}
    step_f = float(cfg["isotherms"]["step_f"])
    iso_min_km = float(cfg["isotherms"].get("min_length_km", 5.0))
    at64 = _naive(ctx.at)
    coords = {"latitude": ag.lat, "longitude": ag.lon}
    dims = ("latitude", "longitude")

    def to_display(a: np.ndarray) -> np.ndarray:
        d = regrid(xr.DataArray(a, coords=coords, dims=dims), ctx.grid.lon, ctx.grid.lat)
        # Offshore map: lakes, reservoirs and SF Bay/Delta (config exclude_water) aren't shown.
        return d if ctx.sea is None else np.where(ctx.sea, d, np.nan)

    out: list[Layer | Vector] = []
    for w in windows:
        w_start = at64 - np.timedelta64(w, "h")
        inside = [s for s in scenes if w_start < s.time <= at64]
        if not inside:
            log(f"sst: no clear scenes in the {w} h window", "warning")
            continue
        c = cp.composite(inside, w_start, at64, pref)
        newest = max(c.newest.values())
        latest = newest_scene_clear(inside, sea_a)
        meta = {
            "sources": sorted(c.scenes),
            "window_h": w,
            "scenes": c.scenes,
            "newest": {k: iso(v) for k, v in sorted(c.newest.items())},
            "data_time": iso(newest),
            "data_time_note": "newest scene or pass in the window",
            # The newest scene alone (clear_frac is the whole composite's coverage).
            "newest_source": latest[0],
            "newest_clear_frac": latest[1],
            "fetch": fetch,
            **({"granules_found": granules} if granules else {}),
            **({"source_errors": errors} if errors else {}),
            **({"source_notes": notes} if notes else {}),
        }
        sst_d = to_display(c.sst)
        age_d = to_display(c.age_h(at64))
        src_d = to_display(np.where(c.source == cp.NO_SOURCE, np.nan, c.source))
        res = fr.detect_fronts_scenes(inside, w_start, at64, sea_a, geo, params, pref)
        smooth_c, _, _, _ = fr.smooth_and_gradient(c.sst, sea_a, geo, params)
        iso_f = fr.isotherms(smooth_c, geo, step_f, iso_min_km)
        sea_frac = float((np.isfinite(c.sst) & sea_a).sum() / max(sea_a.sum(), 1))
        fmeta = {
            "window_h": w,
            "data_time": iso(newest),
            "features": len(res.lines),
            "total_km": round(sum(f["properties"]["length_km"] for f in res.lines), 1),
            "method": "gradient-composite",
            "params": {
                "sigma_km": params.sigma_km,
                "threshold_c_per_km": params.threshold,
                "min_length_km": params.min_length_km,
            },
        }
        imeta = {"window_h": w, "data_time": iso(newest), "step_f": step_f, "features": len(iso_f)}
        out += [
            Layer(f"sst_{w}h", sst_d, vg.SST_C, {**meta, **stats(sst_d, ctx.sea)}),
            Layer(f"sst_{w}h_age", age_d, vg.AGE_H, {**meta, **stats(age_d, ctx.sea)}),
            Layer(
                f"sst_{w}h_source",
                src_d,
                vg.FLAG,
                {**meta, "codes": {str(k): v for k, v in cp.SOURCES.items()}},
            ),
            Vector(f"fronts_{w}h", fr.feature_collection(res.lines, fmeta), fmeta),
            Vector(f"isotherms_{w}h", fr.feature_collection(iso_f, imeta), imeta),
        ]
        log(
            f"sst: {w} h composite {c.scenes}, clear {sea_frac:.0%} of sea; "
            f"{fmeta['features']} front lines ({fmeta['total_km']} km), "
            f"{len(iso_f)} isotherm levels"
        )
    if not out:
        raise RuntimeError("no clear SST in any window")
    return out


sst_composite.retries_inside = True  # type: ignore[attr-defined]


def mur_background(ctx: Context) -> list[Layer]:
    """MUR L4 (gap-free, heavily smoothed in gaps) for the newest day at or before the run, as a
    muted background where the composite has no clear pixel. Never used for fronts."""
    from tunatemp.sources import erddap

    def get(info: erddap.DatasetInfo) -> tuple[xr.Dataset, str, datetime]:
        end = min(ctx.at, info.time_coverage_end or ctx.at)
        ds = erddap.fetch_subset(
            info, ["analysed_sst"], ctx.cfg.bbox, time=(iso(end - timedelta(days=4)), iso(end))
        )
        return ds, info.server, end

    ds, server, end = erddap.from_servers(erddap.PFEG, MUR_DATASET, get)
    # ERDDAP snaps range ends to the nearest timestep, so it can return a day after `end`.
    ds = ds.sel(time=ds.time.values <= _naive(end))
    if ds.sizes["time"] == 0:
        raise RuntimeError("no MUR day in the 4 days before the run")
    day = ds.analysed_sst.isel(time=-1)
    units = str(day.attrs.get("units", "")).lower()
    vals = day - 273.15 if units.startswith("k") else day
    mur_d = regrid(vals, ctx.grid.lon, ctx.grid.lat, "nearest")
    if ctx.sea is not None:  # MUR also covers lakes, reservoirs and SF Bay: background is sea only
        mur_d = np.where(ctx.sea, mur_d, np.nan)
    meta = {
        "sources": ["mur41"],
        "data_date": str(np.datetime_as_string(day.time.values, unit="D")),
        "server": server,
    }
    return [Layer("mur_bg", mur_d, vg.SST_C_COARSE, {**meta, **stats(mur_d, ctx.sea)})]


def newest_scene_clear(scenes: list[Scene], sea: np.ndarray) -> tuple[str, float]:
    """Source and open-sea clear fraction of the newest scene (scenes at the same time merged)."""
    t = max(np.datetime64(s.time, "s") for s in scenes)
    same = [s for s in scenes if np.datetime64(s.time, "s") == t]
    clear = np.logical_or.reduce([np.isfinite(s.sst) for s in same]) & sea
    return same[-1].source, round(float(clear.sum() / max(sea.sum(), 1)), 3)


def days_since_observed(flags: np.ndarray, days: np.ndarray, lookback_days: int) -> np.ndarray:
    """Per cell, whole days from the last step of `days` back to the newest step in which the
    CMEMS INTERPOLATED bit is clear (0 = observed on the newest day). Cells never observed in the
    last `lookback_days` get `lookback_days + 1`. `flags` is (time, y, x), NaN/0 = no flags set;
    land cells come out as observed and are masked by the caller."""
    f = np.nan_to_num(np.asarray(flags, dtype=float)).astype(int)
    observed = (f & CHL_FLAG_INTERPOLATED) == 0
    d = np.asarray(days, dtype="datetime64[D]")
    lag = (d[-1] - d).astype(int)  # days before the newest step
    out = np.full(f.shape[1:], float(lookback_days + 1))
    for k in np.argsort(-lag):  # oldest first, so newer observations overwrite
        if lag[k] <= lookback_days:
            out[observed[k]] = lag[k]
    return out


def newest_filled_day(values: xr.DataArray, what: str, min_frac: float = 0.9) -> int:
    """Index of the newest day of a (loaded) daily CMEMS field that has data: at least `min_frac` ×
    the median count of valid cells. CMEMS lists a new day before filling it in, for an hour or for
    most of a day (2026-12-15: chlorophyll for 12-14 was all NaN from 16Z on; ADR-041)."""
    from tunatemp.currents import newest_full_hour

    counts = np.isfinite(values.values).reshape(values.sizes["time"], -1).sum(axis=1)
    k = newest_full_hour(counts, min_frac)
    if k < 0:
        raise RuntimeError(f"CMEMS {what} has no valid cell over the region")
    if k < len(counts) - 1:
        skipped = [str(np.datetime_as_string(t, unit="D")) for t in values.time.values[k + 1 :]]
        log(f"{what}: {', '.join(skipped)} listed but not filled in yet; using the day before")
    return k


def chl_gapfree(ctx: Context) -> list[Layer]:
    """Newest CMEMS gap-free daily chlorophyll (`chl_gapfilled`, multi-sensor: OLCI, VIIRS,
    MODIS) and, per cell, how many days before that day it was last observed rather than filled
    by interpolation (`chl_obs_age_d`: 0 = observed; `lookback_days + 1` = not in the lookback)."""
    copernicusmarine = _cmems()

    b = ctx.cfg.bbox
    lookback = int(ctx.cfg.raw.get("chlorophyll", {}).get("obs_lookback_days", 7))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ds = copernicusmarine.open_dataset(
            dataset_id=CHL_DATASET,
            variables=["CHL", "flags"],
            minimum_longitude=b.lon_min,
            maximum_longitude=b.lon_max,
            minimum_latitude=b.lat_min,
            maximum_latitude=b.lat_max,
            # Newest day within a week of the run, plus the lookback before it.
            start_datetime=(ctx.at - timedelta(days=7 + lookback)).strftime("%Y-%m-%dT%H:%M:%S"),
            end_datetime=ctx.at.strftime("%Y-%m-%dT%H:%M:%S"),
        )
    if ds.sizes.get("time", 0) == 0:
        raise RuntimeError("no CMEMS chlorophyll in the 7 days before the run")
    ds = ds.load()
    ds = ds.isel(time=slice(newest_filled_day(ds.CHL.where(ds.CHL > 0), "chlorophyll") + 1))
    newest = ds.time.values[-1]
    if newest < np.datetime64(ctx.at.replace(tzinfo=None)) - np.timedelta64(7, "D"):
        raise RuntimeError("no CMEMS chlorophyll in the 7 days before the run")
    ds = ds.sel(time=ds.time >= newest - np.timedelta64(lookback, "D"))
    day = ds.isel(time=-1)
    chl = day.CHL.where(day.CHL > 0)
    log_d = regrid(np.log10(chl), ctx.grid.lon, ctx.grid.lat, "linear")
    chl_d = 10.0**log_d
    if ctx.sea is not None:  # like MUR: open sea only (no lakes, reservoirs or SF Bay)
        chl_d = np.where(ctx.sea, chl_d, np.nan)
    age = xr.DataArray(
        days_since_observed(ds.flags.values, ds.time.values, lookback), coords=day.CHL.coords
    )
    age_d = regrid(age, ctx.grid.lon, ctx.grid.lat, "nearest")
    age_d = np.where(np.isfinite(chl_d), age_d, np.nan)

    data_date = str(np.datetime_as_string(newest, unit="D"))
    meta = {"sources": ["cmems_gapfree_multi"], "data_date": data_date}
    valid = age_d[np.isfinite(age_d)]
    age_meta = {
        **meta,
        "lookback_days": lookback,
        "filled_frac": round(float((valid > 0).mean()), 3) if valid.size else None,
        "unseen_frac": round(float((valid > lookback).mean()), 3) if valid.size else None,
    }
    return [
        Layer("chl_gapfilled", chl_d, vg.CHL, {**meta, **stats(chl_d, ctx.sea)}),
        Layer("chl_obs_age_d", age_d, vg.FLAG, age_meta),
    ]


PASS_FLAGS_DEFAULT = [  # OB.DAAC's standard Level-3 chlorophyll mask
    "ATMFAIL", "LAND", "HILT", "HISATZEN", "STRAYLIGHT", "CLDICE", "COCCOLITH", "LOWLW",
    "CHLWARN", "CHLFAIL", "NAVWARN", "MAXAERITER", "ATMWARN", "HISOLZEN", "NAVFAIL", "FILTER",
    "HIGLINT",
]  # fmt: skip


def chl_latest_pass(ctx: Context) -> list[Layer]:
    """Chlorophyll from the newest PACE OCI overpass alone (`chl_pass`, ADR-033): observed
    pixels only, ~1 km, ~3 h after the pass. The granules of one overpass (one or two orbits
    ~95 min apart) are merged; nothing is composited across days or sensors. A newer overpass
    with less than `min_clear_frac` of the sea clear is skipped and listed in `newer_skipped` with
    how much of the sea it viewed at all (`viewed_frac`: low = the orbit only clipped the region at
    its swath edge; high = cloud)."""
    import earthaccess

    from tunatemp import chlpass
    from tunatemp.sources import pace

    pc = (ctx.cfg.raw.get("chlorophyll") or {}).get("pass") or {}
    lookback_h = float(pc.get("lookback_h", 72))
    gap_h = float(pc.get("pass_gap_h", 3))
    min_clear = float(pc.get("min_clear_frac", 0.02))
    max_frac = float(pc.get("max_pixel_frac", 0.75))
    use_flags = list(pc.get("l2_mask") or PASS_FLAGS_DEFAULT)

    start = ctx.at - timedelta(hours=lookback_h)
    earthaccess.login(strategy="environment")
    entries = pace.search(ctx.cfg, start, ctx.at)
    if not entries:
        # A retry can't change what the catalogue holds (search errors themselves are retried).
        raise NoRetry(f"no PACE granules over the region in the {lookback_h:.0f} h before the run")
    cache = pace.PassCache(ctx.store, ctx.grid, use_flags, max_frac)
    times = [pace.granule_time(r) for r in entries]
    have: dict[np.datetime64, pace.Granule] = {}
    todo = []
    for r, t in zip(entries, times, strict=True):
        g = cache.get(t)
        if g is None:
            todo.append(r)
        else:
            have[t] = g
    new, errors = pace.download(todo, ctx.grid, use_flags, max_frac)
    for g in new:
        cache.put(g)
        have[g.time] = g
    pruned = cache.prune(_naive(start) - np.timedelta64(24, "h"))
    log(
        f"chl pass: {len(entries)} granules, {len(entries) - len(todo)} cached, {len(new)} new"
        + (f", {len(errors)} failed" if errors else "")
        + (f"; cache {cache.stored} stored, {pruned} pruned" if cache.store is not None else "")
    )

    sea = ctx.sea if ctx.sea is not None else np.ones(ctx.grid.shape, bool)
    skipped: list[dict[str, Any]] = []
    for idx in chlpass.group_passes(times, gap_h):
        ts = sorted(times[i] for i in idx)
        grids = [have[t].log_chl for t in ts if t in have and have[t].log_chl is not None]
        merged = chlpass.merge_pass(grids) if grids else np.full(ctx.grid.shape, np.nan)
        merged = np.where(sea, merged, np.nan)
        clear = float(np.isfinite(merged[sea]).mean()) if sea.any() else 0.0
        views = [have[t].viewed for t in ts if t in have and have[t].viewed is not None]
        viewed = np.logical_or.reduce(views) if views else np.zeros(ctx.grid.shape, bool)
        viewed_frac = float(viewed[sea].mean()) if sea.any() else 0.0
        missing = sum(t not in have for t in ts)  # failed downloads: maybe a partial pass
        if clear < min_clear:
            skipped.append(
                {
                    "time": iso(ts[-1]),
                    "clear_frac": round(clear, 3),
                    "viewed_frac": round(viewed_frac, 3),
                }
            )
            continue
        chl = 10.0**merged
        meta: dict[str, Any] = {
            "sources": ["pace_oci_l2_nrt"],
            "data_time": iso(ts[-1]),
            "pass_start": iso(ts[0]),
            "granules": len(ts),
            "viewed_frac": round(viewed_frac, 3),
            **stats(chl, ctx.sea),
        }
        if missing:
            meta["granules_failed"] = missing
        if skipped:
            meta["newer_skipped"] = skipped
        return [Layer("chl_pass", chl, vg.CHL, meta)]
    raise NoRetry(
        f"no PACE overpass in the {lookback_h:.0f} h before the run had ≥ {min_clear:.0%} of the "
        f"sea clear ({len(skipped)} overpasses: cloud, or only the swath edge)"
        + (f"; download errors: {errors[0]}" if errors else "")
    )


def _hfr_hours(ctx: Context, hours: int) -> tuple[xr.Dataset, str, datetime, datetime]:
    """HF radar u/v for the `hours` before the run: NDBC's THREDDS first (upstream of ERDDAP,
    1–4 h fresher, no ERDDAP blacklist or reloads), then the PFEG ERDDAPs. Same data on the same
    6 km grid (2026-12-05: 25 shared hours identical). Raises NoRetry only if every source did."""
    from tunatemp.sources import erddap, ndbc

    try:
        start = ctx.at - timedelta(hours=hours)
        ds, newest = ndbc.fetch(ctx.cfg.bbox, start, ctx.at)
        log(f"currents: NDBC newest hour {newest:%Y-%m-%dT%H}Z")
        return ds, ndbc.SERVER, start, ctx.at
    except Exception as e:  # noqa: BLE001 — fall back to ERDDAP, report both if that fails too
        ndbc_err = e
        log(f"currents: NDBC failed ({describe_error(e, 300)}); trying ERDDAP")

    def get(info: erddap.DatasetInfo) -> tuple[xr.Dataset, str, datetime, datetime]:
        end = min(ctx.at, info.time_coverage_end or ctx.at)
        # A few hours more than the mean so a late-arriving newest hour still gets a full window.
        start = end - timedelta(hours=hours)
        ds = erddap.fetch_subset(
            info, ["water_u", "water_v"], ctx.cfg.bbox, time=(iso(start), iso(end))
        )
        return ds, info.server, start, end

    try:
        return erddap.from_servers(erddap.PFEG, HFR_DATASET, get)
    except Exception as e:
        msg = f"dods.ndbc.noaa.gov: {describe_error(ndbc_err, 400)} | {describe_error(e, 600)}"
        if isinstance(e, NoRetry) and isinstance(ndbc_err, NoRetry):
            raise NoRetry(msg) from e
        raise RuntimeError(msg) from e


def hf_radar_currents(ctx: Context) -> list[Vector]:
    """HF radar surface currents (HFRNet 6 km hourly totals) as arrow points, after QC
    (`currents.qc`): `currents_hfr_1h`, the newest hour at or before the run, and
    `currents_hfr_25h`, the 25 h mean ending at that hour (tides mostly removed). Only cells
    with radar coverage; nothing is extrapolated."""
    from tunatemp import currents as cu

    p = cu.CurrentParams.from_config(ctx.cfg.raw)
    ds, server, start, end = _hfr_hours(ctx, p.fetch_hours)
    # ERDDAP snaps range ends to the nearest timestep: keep only hours in the window.
    t = ds.time.values
    ds = ds.sel(time=(t > _naive(start)) & (t <= _naive(end)))
    lon, lat = ds.longitude.values, ds.latitude.values
    u, v = cu.qc(ds.water_u.values.astype(float), ds.water_v.values.astype(float), p)
    try:
        sea = open_sea_mask(ctx.cfg, lon, lat)
        u, v = np.where(sea, u, np.nan), np.where(sea, v, np.nan)
    except Exception as e:  # noqa: BLE001 — the mask only trims bay/land cells
        log(f"currents: open-sea mask unavailable ({e}); keeping all cells", "warning")
    counts = np.isfinite(u).reshape(u.shape[0], -1).sum(axis=1)
    k = cu.newest_full_hour(counts, p.newest_min_frac)
    if k < 0:
        raise RuntimeError(f"no HF radar vectors in the {p.fetch_hours} h before {iso(end)}")
    newest = ds.time.values[k]
    age_h = (_naive(ctx.at) - newest) / np.timedelta64(1, "h")
    if age_h > p.max_age_h:
        # Stale, not broken: retrying won't help. Failing lets carry-forward and the app say so,
        # instead of publishing day-old arrows as "the latest hour" (2026-12-13 HFRNet outage).
        raise NoRetry(
            f"HF radar feed stalled: newest hour {iso(newest)} is {age_h:.0f} h before the run "
            f"(limit currents.max_age_h = {p.max_age_h:g})"
        )
    if k < len(counts) - 1:
        log(
            f"currents: newest hours still filling in (vectors {counts[k + 1 :].tolist()}); "
            f"latest hour is {iso(ds.time.values[k])} ({int(counts[k])} vectors)"
        )
    in_mean = (ds.time.values > newest - np.timedelta64(p.mean_hours, "h")) & (
        ds.time.values <= newest
    )
    mu, mv, n = cu.tidal_mean(u[in_mean], v[in_mean], p.mean_min_hours)

    base = {
        "sources": [HFR_DATASET.lower()],  # same product whether from NDBC or ERDDAP
        "data_time": iso(newest),
        "server": server,
        "units": "m s-1",
        "qc": {
            "max_speed_m_s": p.max_speed,
            "neighbor_max_diff_m_s": p.neighbor_max_diff,
            "min_neighbors": p.min_neighbors,
            "newest_min_frac": p.newest_min_frac,
        },
    }
    out = []
    for name, feats, extra in (
        ("currents_hfr_1h", cu.arrow_features(lon, lat, u[k], v[k]), {"window_h": 1}),
        (
            "currents_hfr_25h",
            cu.arrow_features(lon, lat, mu, mv, n),
            {
                "window_h": p.mean_hours,
                "hours_in_window": int(in_mean.sum()),
                "min_hours": p.mean_min_hours,
            },
        ),
    ):
        meta = {**base, **extra, "features": len(feats)}
        out.append(
            Vector(name, {"type": "FeatureCollection", "properties": meta, "features": feats}, meta)
        )
        log(f"currents: {name} {len(feats)} vectors, newest hour {iso(newest)}")
    return out


def altimetry(ctx: Context) -> list[Layer | Vector]:
    """Newest CMEMS DUACS L4 daily sea level (0.125°) at or before the run.

    `ssh_anom`: sea-level anomaly minus its mean over the region (m), so eddies and meanders
    show as highs and lows around zero rather than a seasonal offset over everything.
    `ssh_currents`: absolute geostrophic currents (`ugos`, `vgos`) as arrow points, like the
    HF radar layers.

    The request reaches one source cell past the bbox, so the display grid's edge rows sit between
    source cells and interpolate (centres are 0.125° apart; a bbox edge can be up to a cell from the
    nearest centre). The anomaly is interpolated from every cell CMEMS has, including coastal cells
    whose centre falls on land in MUR's mask (the L4 map has values there): masking those first
    left blocky gaps of up to ~12 km along the shore. The display sea mask is applied afterwards.
    The regional mean and the arrows use open-sea cells inside the bbox only."""
    copernicusmarine = _cmems()

    from tunatemp import currents as cu

    b = ctx.cfg.bbox
    pad = SSH_RES_DEG
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ds = copernicusmarine.open_dataset(
            dataset_id=SSH_DATASET,
            variables=["sla", "ugos", "vgos"],
            minimum_longitude=b.lon_min - pad,
            maximum_longitude=b.lon_max + pad,
            minimum_latitude=b.lat_min - pad,
            maximum_latitude=b.lat_max + pad,
            start_datetime=(ctx.at - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S"),
            end_datetime=ctx.at.strftime("%Y-%m-%dT%H:%M:%S"),
        )
    ds = ds.sel(time=ds.time.values <= _naive(ctx.at))
    if ds.sizes.get("time", 0) == 0:
        raise RuntimeError("no CMEMS sea level in the 7 days before the run")
    ds = ds.load()
    day = ds.isel(time=newest_filled_day(ds.sla, "sea level")).sortby("latitude")
    lon, lat = day.longitude.values, day.latitude.values
    try:
        sea = open_sea_mask(ctx.cfg, lon, lat)
    except Exception as e:  # noqa: BLE001
        log(f"ssh: open-sea mask unavailable ({e}); using all cells", "warning")
        sea = np.ones((lat.size, lon.size), bool)
    inside = ((lat >= b.lat_min) & (lat <= b.lat_max))[:, None] & (
        (lon >= b.lon_min) & (lon <= b.lon_max)
    )[None, :]
    sea = sea & inside
    sla_sea = np.where(sea, day.sla.values, np.nan)
    if not np.isfinite(sla_sea).any():
        raise RuntimeError("CMEMS sea level has no valid cell over the region")
    mean = float(np.nanmean(sla_sea))
    anom_d = regrid(day.sla - mean, ctx.grid.lon, ctx.grid.lat, "linear")
    if ctx.sea is not None:
        anom_d = np.where(ctx.sea, anom_d, np.nan)

    data_date = str(np.datetime_as_string(day.time.values, unit="D"))
    meta = {"sources": ["cmems_duacs_l4_nrt"], "data_date": data_date}
    u = np.where(sea, day.ugos.values, np.nan)
    v = np.where(sea, day.vgos.values, np.nan)
    # 0.125° is ~2× the HF radar grid: shift the thinning levels one step.
    feats = cu.arrow_features(lon, lat, u, v, coarser=1)
    vmeta = {**meta, "units": "m s-1", "kind": "geostrophic", "features": len(feats)}
    log(
        f"ssh: {data_date}, regional mean SLA {mean * 100:+.1f} cm, {len(feats)} geostrophic arrows"
    )
    return [
        Layer(
            "ssh_anom",
            anom_d,
            vg.SSH_M,
            {**meta, "sla_regional_mean_m": round(mean, 4), **stats(anom_d, ctx.sea)},
        ),
        Vector(
            "ssh_currents",
            {"type": "FeatureCollection", "properties": vmeta, "features": feats},
            vmeta,
        ),
    ]


def buoy_obs(ctx: Context) -> list[Vector]:
    """Newest water temperature, wind and waves at each moored NDBC station in the region (the
    yellow dots of the landmarks layer, ADR-028/029) as `buoys` GeoJSON points. A station with no
    5-day file (404: not reporting) or no reading in the last `buoys.max_age_h` is listed without
    readings. Raises only if the station list or every station's download failed."""
    from concurrent.futures import ThreadPoolExecutor

    import httpx

    from tunatemp import buoys as bu
    from tunatemp.landmarks import ndbc_buoys
    from tunatemp.sources.erddap import only_noaa

    raw = ctx.cfg.raw.get("buoys", {})
    max_age_h = float(raw.get("max_age_h", bu.MAX_AGE_H))
    m = float(ctx.cfg.raw.get("landmarks", {}).get("margin_deg", 0.0))
    b = ctx.cfg.bbox
    headers = {"User-Agent": "tunatemp"}
    hooks = {"request": [only_noaa]}
    with httpx.Client(
        timeout=20, headers=headers, follow_redirects=True, event_hooks=hooks
    ) as client:
        r = client.get(bu.STATIONS)
        r.raise_for_status()
        stations = ndbc_buoys(r.text, [b.lon_min - m, b.lat_min - m, b.lon_max + m, b.lat_max + m])
        if not stations:
            raise RuntimeError("no NDBC buoys in the region")

        def get(st: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None, str | None]:
            try:
                resp = client.get(bu.FIVE_DAY.format(id=st["id"]))
                if resp.status_code == 404:
                    return st, {}, None  # not reporting
                resp.raise_for_status()
                return st, bu.latest(bu.parse_5day(resp.text), ctx.at, max_age_h), None
            except Exception as e:  # noqa: BLE001 — one station must not sink the others
                return st, None, f"{st['id']}: {describe_error(e, 200)}"

        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(get, stations))

    errors = [e for _, _, e in results if e]
    if len(errors) == len(results):
        raise RuntimeError("every buoy download failed: " + " | ".join(errors[:3]))
    feats = []
    for st, obs, _ in results:
        props = {"id": st["id"], "name": st["name"], "owner": st["owner"], **(obs or {})}
        feats.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [st["lon"], st["lat"]]},
                "properties": props,
            }
        )
    with_obs = [f["properties"] for f in feats if bu.newest_time(f["properties"])]
    newest = max((bu.newest_time(p) for p in with_obs), default=None)
    meta: dict[str, Any] = {
        "sources": ["ndbc_5day2"],
        "server": "https://www.ndbc.noaa.gov",
        "features": len(feats),
        "reporting": len(with_obs),
        "max_age_h": max_age_h,
    }
    if newest:
        meta["data_time"] = newest
    if errors:
        meta["station_errors"] = errors
    log(
        f"buoys: {len(with_obs)}/{len(feats)} reporting, newest {newest}"
        + (f"; failed {len(errors)}: {'; '.join(errors)}" if errors else "")
    )
    fc = {"type": "FeatureCollection", "properties": meta, "features": feats}
    return [Vector("buoys", fc, meta)]


# Layers each group publishes, so a failed group can mark every one of them missing in the
# manifest (the app looks layers up by name, not by group).
def _sst_names(cfg: Config) -> list[str]:
    return [
        n
        for w in sorted(int(w) for w in cfg["composite"]["windows_h"])
        for n in (
            f"sst_{w}h",
            f"sst_{w}h_age",
            f"sst_{w}h_source",
            f"fronts_{w}h",
            f"isotherms_{w}h",
        )
    ]


sst_composite.layer_names = _sst_names  # type: ignore[attr-defined]
chl_gapfree.layer_names = lambda cfg: ["chl_gapfilled", "chl_obs_age_d"]  # type: ignore[attr-defined]
chl_latest_pass.layer_names = lambda cfg: ["chl_pass"]  # type: ignore[attr-defined]
mur_background.layer_names = lambda cfg: ["mur_bg"]  # type: ignore[attr-defined]
altimetry.layer_names = lambda cfg: ["ssh_anom", "ssh_currents"]  # type: ignore[attr-defined]
hf_radar_currents.layer_names = lambda cfg: ["currents_hfr_1h", "currents_hfr_25h"]  # type: ignore[attr-defined]
buoy_obs.layer_names = lambda cfg: ["buoys"]  # type: ignore[attr-defined]

# name → (function, is an SST layer group). A run publishes only if an SST group succeeded.
GROUPS = {
    "sst": (sst_composite, True),
    "chl": (chl_gapfree, False),
    "chlpass": (chl_latest_pass, False),
    "mur": (mur_background, False),
    "currents": (hf_radar_currents, False),
    "ssh": (altimetry, False),
    "buoys": (buoy_obs, False),
}
