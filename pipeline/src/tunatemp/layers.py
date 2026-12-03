"""Phase 1 layers: each function fetches one source and returns value-grid layers on the display
grid. A layer function raises on failure; `run.py` turns that into `status: missing`."""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import xarray as xr

from tunatemp import valuegrid as vg
from tunatemp.config import Config
from tunatemp.grid import DisplayGrid, regrid

GOES_SERVER = "https://coastwatch.pfeg.noaa.gov/erddap"
GOES_DATASET = "goes_west"  # ACSPO GOES-18 L3C, hourly 0.02° (ADR-011)
CHL_DATASET = "cmems_obs-oc_glo_bgc-plankton_nrt_l4-gapfree-multi-4km_P1D"  # ADR-012
CHL_FLAG_INTERPOLATED = 2


@dataclass
class Layer:
    name: str
    values: np.ndarray  # display grid, (height, width), north first
    enc: vg.Encoding
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Context:
    cfg: Config
    at: datetime  # run time (UTC, on the hour)
    grid: DisplayGrid
    sea: np.ndarray | None  # open-sea mask on the display grid; None if it couldn't be built


def iso(t: datetime | np.datetime64) -> str:
    if isinstance(t, np.datetime64):
        t = datetime.fromtimestamp(t.astype("datetime64[s]").astype(int), tz=UTC)
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def stats(values: np.ndarray, sea: np.ndarray | None) -> dict[str, Any]:
    """clear_frac over open sea, and the 2nd–98th percentile range there (for default colours)."""
    if sea is None or not sea.any():
        return {}
    v = values[sea]
    ok = np.isfinite(v)
    out: dict[str, Any] = {"clear_frac": round(float(ok.mean()), 3)}
    if ok.any():
        lo, hi = np.percentile(v[ok], [2, 98])
        out["range"] = [round(float(lo), 3), round(float(hi), 3)]
    return out


def latest_clear(sst: np.ndarray, times: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For a (time, y, x) stack with NaN where not clear, the newest clear value per pixel and
    the time it was observed (NaT where never clear)."""
    valid = np.isfinite(sst)
    any_valid = valid.any(axis=0)
    last = sst.shape[0] - 1 - np.argmax(valid[::-1], axis=0)
    vals = np.take_along_axis(sst, last[None], axis=0)[0]
    t = np.asarray(times)[last]
    vals = np.where(any_valid, vals, np.nan)
    t = np.where(any_valid, t, np.array("NaT", dtype=t.dtype))
    return vals, t


def sst_goes(ctx: Context) -> list[Layer]:
    """`sst_24h` (newest clear GOES-18 pixel in the window, minus SSES bias) and its age in hours.

    Phase 3 adds VIIRS passes to the same layer names, so the frontend doesn't change.
    """
    from tunatemp.sources import erddap

    window_h = int(ctx.cfg["composite"]["windows_h"][0])
    q_min = int(ctx.cfg["composite"]["quality_level_min"])
    start = ctx.at - timedelta(hours=window_h)
    info = erddap.fetch_info(GOES_SERVER, GOES_DATASET)
    ds = erddap.fetch_subset(
        info,
        ["sea_surface_temperature", "quality_level", "sses_bias"],
        ctx.cfg.bbox,
        time=(iso(start), iso(ctx.at)),
    )
    # ERDDAP's time range is inclusive; keep scenes in (at - window, at].
    ds = ds.sel(time=slice(np.datetime64(iso(start)[:-1]) + np.timedelta64(1, "s"), None))
    if ds.sizes["time"] == 0:
        raise RuntimeError(f"no GOES scenes in the {window_h} h before {iso(ctx.at)}")
    bias = ds.sses_bias.fillna(0.0)
    sst = (ds.sea_surface_temperature - bias).where(ds.quality_level >= q_min)
    vals, t = latest_clear(sst.values, ds.time.values)
    at64 = np.datetime64(iso(ctx.at)[:-1])
    age = (at64 - t) / np.timedelta64(1, "h")  # NaN where NaT

    coords = {"latitude": ds.latitude, "longitude": ds.longitude}
    dims = ("latitude", "longitude")
    lon, lat = ctx.grid.lon, ctx.grid.lat
    sst_d = regrid(xr.DataArray(vals, coords=coords, dims=dims), lon, lat, "nearest")
    age_d = regrid(xr.DataArray(age, coords=coords, dims=dims), lon, lat, "nearest")

    newest = ds.time.values[-1]
    meta = {
        "sources": ["goes18"],
        "window_h": window_h,
        "scenes": int(ds.sizes["time"]),
        "data_time": iso(newest),
        "data_time_note": "newest GOES-18 scene in the window",
    }
    return [
        Layer("sst_24h", sst_d, vg.SST_C, {**meta, **stats(sst_d, ctx.sea)}),
        Layer("sst_24h_age", age_d, vg.AGE_H, {**meta, **stats(age_d, ctx.sea)}),
    ]


def chl_gapfree(ctx: Context) -> list[Layer]:
    """Newest CMEMS gap-free daily chlorophyll (`chl_gapfilled`) and which cells were filled
    by interpolation rather than observed (`chl_interp`, 1 = filled)."""
    import copernicusmarine

    b = ctx.cfg.bbox
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ds = copernicusmarine.open_dataset(
            dataset_id=CHL_DATASET,
            variables=["CHL", "flags"],
            minimum_longitude=b.lon_min,
            maximum_longitude=b.lon_max,
            minimum_latitude=b.lat_min,
            maximum_latitude=b.lat_max,
            start_datetime=(ctx.at - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S"),
            end_datetime=ctx.at.strftime("%Y-%m-%dT%H:%M:%S"),
        )
    if ds.sizes.get("time", 0) == 0:
        raise RuntimeError("no CMEMS chlorophyll in the 7 days before the run")
    day = ds.isel(time=-1).load()
    chl = day.CHL.where(day.CHL > 0)
    log_d = regrid(np.log10(chl), ctx.grid.lon, ctx.grid.lat, "linear")
    chl_d = 10.0**log_d
    flags = regrid(day.flags.fillna(0), ctx.grid.lon, ctx.grid.lat, "nearest")
    interp = np.where(
        np.isfinite(chl_d), (np.nan_to_num(flags).astype(int) & CHL_FLAG_INTERPOLATED) > 0, np.nan
    ).astype(float)

    data_date = str(np.datetime_as_string(day.time.values, unit="D"))
    meta = {"sources": ["cmems_gapfree_multi"], "data_date": data_date}
    filled = interp[np.isfinite(interp)]
    return [
        Layer("chl_gapfilled", chl_d, vg.CHL, {**meta, **stats(chl_d, ctx.sea)}),
        Layer(
            "chl_interp",
            interp,
            vg.FLAG,
            {**meta, "filled_frac": round(float(filled.mean()), 3) if filled.size else None},
        ),
    ]


# name → (function, is an SST layer group). A run publishes only if an SST group succeeded.
GROUPS = {
    "sst": (sst_goes, True),
    "chl": (chl_gapfree, False),
}
