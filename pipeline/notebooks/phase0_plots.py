# %% [markdown]
# # Phase 0 — plot the latest data from every source for the region
#   uv run --env-file .env python notebooks/phase0_plots.py [--at YYYY-MM-DDTHH:MM]
# Writes pipeline/out/phase0_<time>.png (gitignored). One panel per source; each source fails
# independently, and a failed panel says why.

# %%
from __future__ import annotations

import argparse
import tempfile
import traceback
from datetime import UTC, datetime, timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import xarray as xr  # noqa: E402
from matplotlib.colors import LogNorm  # noqa: E402

from tunatemp.config import load_config  # noqa: E402
from tunatemp.sources import erddap  # noqa: E402

CW = "https://coastwatch.noaa.gov/erddap"
WC = "https://coastwatch.pfeg.noaa.gov/erddap"
OUT = Path(__file__).resolve().parents[1] / "out"

cfg = load_config()
B = cfg.bbox
PORT = cfg["region"]["home_port"]
SST_RANGE_C = tuple((f - 32) / 1.8 for f in cfg["display"]["sst_range_f_by_month"][11])  # Dec


def iso(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def lat_slice(ds: xr.Dataset, name: str = "lat") -> slice:
    lat = ds[name].values
    return slice(B.lat_max, B.lat_min) if lat[0] > lat[-1] else slice(B.lat_min, B.lat_max)


def utc_from(t) -> datetime:
    return datetime.fromtimestamp(np.datetime64(t, "s").astype(int), tz=UTC)


# %% Loaders: each returns (DataArray 2-D lat/lon, subtitle) or a dict for vectors.
def goes_latest_clear(at: datetime):
    """Most recent clear GOES-18 pixel over the past 24 h, and its age in hours."""
    info = erddap.fetch_info(WC, "goes_west")
    ds = erddap.fetch_subset(
        info,
        ["sea_surface_temperature", "quality_level"],
        B,
        time=(iso(at - timedelta(hours=24)), iso(at)),
    )
    sst = ds.sea_surface_temperature.where(ds.quality_level == 5)
    valid = np.isfinite(sst.values)
    # index of the last valid time per pixel
    idx = np.where(valid.any(0), valid.shape[0] - 1 - np.argmax(valid[::-1], axis=0), -1)
    vals = np.take_along_axis(sst.values, np.clip(idx, 0, None)[None], axis=0)[0]
    vals[idx < 0] = np.nan
    times = ds.time.values
    age = (np.datetime64(at.replace(tzinfo=None)) - times[np.clip(idx, 0, None)]) / np.timedelta64(
        1, "h"
    )
    age[idx < 0] = np.nan
    coords = {"latitude": ds.latitude, "longitude": ds.longitude}
    out = xr.DataArray(vals, coords=coords, dims=("latitude", "longitude"))
    age_da = xr.DataArray(age, coords=coords, dims=("latitude", "longitude"))
    clear = np.isfinite(vals).mean()
    sub = f"{len(times)} hourly scenes to {utc_from(times[-1]):%m-%d %H}Z; clear {clear:.0%}"
    return out, sub, age_da


def viirs_best_pass(short_name: str, at: datetime):
    """The pass with the most clear pixels over the bbox in the 36 h before `at`."""
    import earthaccess

    earthaccess.login(strategy="environment")
    res = earthaccess.search_data(
        short_name=short_name,
        bounding_box=(B.lon_min, B.lat_min, B.lon_max, B.lat_max),
        temporal=(at - timedelta(hours=36), at),
    )
    best = None
    with tempfile.TemporaryDirectory() as tmp:
        for path in earthaccess.download(res, tmp):
            with xr.open_dataset(path) as ds:
                sub = ds.sel(lat=lat_slice(ds), lon=slice(B.lon_min, B.lon_max)).load()
            sst = sub.sea_surface_temperature.where(sub.quality_level == 5).squeeze() - 273.15
            frac = float(np.isfinite(sst.values).mean())
            if best is None or frac > best[1]:
                best = (sst, frac, utc_from(sub.time.values[0]))
    if best is None:
        raise RuntimeError("no granules")
    sst, frac, t = best
    return sst, f"best of {len(res)} passes: {t:%m-%d %H:%M}Z, clear {frac:.0%}"


def mur_latest():
    info = erddap.fetch_info(WC, "jplMURSST41")
    ds = erddap.fetch_subset(info, ["analysed_sst"], B)
    return ds.analysed_sst.squeeze(), f"{utc_from(ds.time.values[0]):%Y-%m-%d}"


def cmems(dataset_id: str, variables: list[str]):
    import copernicusmarine

    ds = copernicusmarine.open_dataset(
        dataset_id=dataset_id,
        variables=variables,
        minimum_longitude=B.lon_min,
        maximum_longitude=B.lon_max,
        minimum_latitude=B.lat_min,
        maximum_latitude=B.lat_max,
        start_datetime=(datetime.now(UTC) - timedelta(days=7)).strftime("%Y-%m-%d"),
    )
    return ds.isel(time=-1).load()


def chl_gapfree():
    ds = cmems("cmems_obs-oc_glo_bgc-plankton_nrt_l4-gapfree-multi-4km_P1D", ["CHL", "flags"])
    interp = (np.nan_to_num(ds.flags.values).astype(int) & 2) > 0
    frac_obs = 1 - interp[np.isfinite(ds.CHL.values)].mean()
    return ds.CHL, f"{utc_from(ds.time.values):%Y-%m-%d}; observed {frac_obs:.0%}", interp


def pace_latest():
    import earthaccess

    earthaccess.login(strategy="environment")
    res = earthaccess.search_data(
        short_name="PACE_OCI_L3M_BGC_NRT",
        temporal=(datetime.now(UTC) - timedelta(days=5), datetime.now(UTC)),
    )
    daily = [
        r for r in res if ".DAY." in r["meta"]["native-id"] and "4km" in r["meta"]["native-id"]
    ]
    g = max(daily, key=lambda r: r["meta"]["native-id"])
    with xr.open_dataset(earthaccess.open([g])[0], engine="h5netcdf") as ds:
        chl = ds.chlor_a.sel(lat=lat_slice(ds), lon=slice(B.lon_min, B.lon_max)).load()
    return (
        chl,
        f"{g['meta']['native-id'].split('.')[1]}; clear {np.isfinite(chl.values).mean():.0%}",
    )


def hfr_latest():
    info = erddap.fetch_info(WC, "ucsdHfrW6")
    ds = erddap.fetch_subset(info, ["water_u", "water_v"], B)
    u, v = ds.water_u.squeeze(), ds.water_v.squeeze()
    return {"u": u, "v": v, "sub": f"{utc_from(ds.time.values[0]):%m-%d %H}Z"}


def ssh_latest():
    ds = cmems("cmems_obs-sl_glo_phy-ssh_nrt_allsat-l4-duacs-0.125deg_P1D", ["sla", "ugos", "vgos"])
    return {
        "sla": ds.sla,
        "u": ds.ugos,
        "v": ds.vgos,
        "sub": f"{utc_from(ds.time.values):%Y-%m-%d}",
    }


# %% Plotting
def axes_setup(ax, title: str, sub: str):
    ax.set_title(f"{title}\n{sub}", fontsize=9)
    ax.set_xlim(B.lon_min, B.lon_max)
    ax.set_ylim(B.lat_min, B.lat_max)
    ax.set_aspect(1 / np.cos(np.deg2rad((B.lat_min + B.lat_max) / 2)))
    ax.plot(PORT["lon"], PORT["lat"], "k^", ms=5)
    ax.tick_params(labelsize=7)
    ax.set_facecolor("#d9d4c7")  # land / no data


def raster(ax, da, **kw):
    lat = next(n for n in da.dims if n.startswith("lat"))
    lon = next(n for n in da.dims if n.startswith("lon"))
    return ax.pcolormesh(da[lon], da[lat], da.transpose(lat, lon), shading="nearest", **kw)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--at", help="UTC time for the GOES/VIIRS window (default now)")
    args = p.parse_args()
    at = datetime.fromisoformat(args.at).replace(tzinfo=UTC) if args.at else datetime.now(UTC)
    at = at.replace(minute=0, second=0, microsecond=0)

    panels = [
        ("GOES-18 latest clear (24 h), °C", lambda: goes_latest_clear(at)),
        ("GOES-18 age of latest clear, h", None),  # filled from the panel above
        ("VIIRS NOAA-20 best pass, °C", lambda: viirs_best_pass("VIIRS_N20-STAR-L3U-v2.80", at)),
        ("VIIRS NOAA-21 best pass, °C", lambda: viirs_best_pass("N21-VIIRS-L3U-ACSPO-v2.80", at)),
        ("MUR L4 (background), °C", mur_latest),
        ("CMEMS gap-free chl, mg/m³ (dots = filled)", chl_gapfree),
        ("PACE OCI chl, mg/m³", pace_latest),
        ("HF radar 6 km, m/s", hfr_latest),
        ("CMEMS SLA (m) + geostrophic currents", ssh_latest),
    ]
    fig, axs = plt.subplots(3, 3, figsize=(13, 15), constrained_layout=True)
    goes_age = None
    for ax, (title, load) in zip(axs.flat, panels, strict=True):
        try:
            if load is None:
                if goes_age is None:
                    raise RuntimeError("GOES panel failed")
                m = raster(ax, goes_age, cmap="magma_r", vmin=0, vmax=24)
                axes_setup(ax, title, "")
                fig.colorbar(m, ax=ax, shrink=0.7)
                continue
            r = load()
            if isinstance(r, dict) and "sla" in r:
                m = raster(ax, r["sla"], cmap="RdBu_r", vmin=-0.2, vmax=0.2)
                ax.quiver(
                    r["u"].longitude,
                    r["u"].latitude,
                    r["u"].values,
                    r["v"].values,
                    scale=4,
                    width=0.003,
                )
                fig.colorbar(m, ax=ax, shrink=0.7)
                axes_setup(ax, title, r["sub"])
            elif isinstance(r, dict):
                speed = np.hypot(r["u"], r["v"])
                m = raster(ax, speed, cmap="viridis", vmin=0, vmax=0.6)
                s = (slice(None, None, 2), slice(None, None, 2))
                ax.quiver(
                    r["u"].longitude[s[1]],
                    r["u"].latitude[s[0]],
                    r["u"].values[s],
                    r["v"].values[s],
                    scale=8,
                    width=0.003,
                )
                fig.colorbar(m, ax=ax, shrink=0.7)
                axes_setup(ax, title, r["sub"])
            else:
                da, sub, *extra = r
                if "chl" in title:
                    m = raster(ax, da, cmap="viridis", norm=LogNorm(0.05, 10))
                    if extra:  # interpolated mask → dots
                        interp = extra[0]
                        yy, xx = np.nonzero(interp[::3, ::3])
                        ax.plot(
                            da.longitude.values[::3][xx],
                            da.latitude.values[::3][yy],
                            ",",
                            color="white",
                            alpha=0.6,
                        )
                else:
                    m = raster(ax, da, cmap="turbo", vmin=SST_RANGE_C[0], vmax=SST_RANGE_C[1])
                    if extra:
                        goes_age = extra[0]
                fig.colorbar(m, ax=ax, shrink=0.7)
                axes_setup(ax, title, sub)
        except Exception as e:  # noqa: BLE001 — one source never blocks the others
            traceback.print_exc()
            axes_setup(ax, title, f"FAILED: {type(e).__name__}: {str(e)[:60]}")
    fig.suptitle(f"TunaTemp Phase 0 — {cfg['region']['name']} — window ending {at:%Y-%m-%d %H}Z")
    OUT.mkdir(exist_ok=True)
    path = OUT / f"phase0_{at:%Y%m%dT%H}Z.png"
    fig.savefig(path, dpi=80)
    print(path)


if __name__ == "__main__":
    main()
