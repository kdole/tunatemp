# %% [markdown]
# # Phase 0 — check the sources that need accounts
# Run with credentials from pipeline/.env:
#   uv run --env-file .env python notebooks/phase0_auth_sources.py [nasa] [cmems]
# Results go in docs/data-sources.md.

# %%
from __future__ import annotations

import sys
import tempfile
from datetime import UTC, datetime, timedelta

import numpy as np
import xarray as xr

from tunatemp.config import load_config

cfg = load_config()
B = cfg.bbox
now = datetime.now(UTC)


def summarize(label: str, da: xr.DataArray, newest: datetime | None, extra: dict | None = None):
    a = da.squeeze().values
    finite = np.isfinite(a)
    print(f"\n## {label}")
    print(f"  newest: {newest.isoformat() if newest else None}")
    if newest:
        print(f"  behind_h: {(now - newest).total_seconds() / 3600:.1f}")
    print(f"  shape: {a.shape}  valid_frac: {finite.mean():.3f}")
    if finite.any():
        print(f"  range: {np.nanmin(a):.3f} .. {np.nanmax(a):.3f} {da.attrs.get('units', '')}")
    for k, v in (extra or {}).items():
        print(f"  {k}: {v}")


def lat_slice(ds: xr.Dataset, name: str = "lat") -> slice:
    lat = ds[name].values
    return slice(B.lat_max, B.lat_min) if lat[0] > lat[-1] else slice(B.lat_min, B.lat_max)


# %% NASA: PO.DAAC VIIRS L3U per-pass SST, OB.DAAC PACE
def check_nasa() -> None:
    import earthaccess

    earthaccess.login(strategy="environment")
    bbox = (B.lon_min, B.lat_min, B.lon_max, B.lat_max)

    for short_name in ("VIIRS_N20-STAR-L3U-v2.80", "N21-VIIRS-L3U-ACSPO-v2.80"):
        try:
            res = earthaccess.search_data(
                short_name=short_name,
                bounding_box=bbox,
                temporal=(now - timedelta(hours=36), now),
            )
            print(f"\n{short_name}: {len(res)} granules over the bbox in the last 36 h")
            if not res:
                continue
            # Newest granule that actually covers the bbox.
            g = max(
                res, key=lambda r: r["umm"]["TemporalExtent"]["RangeDateTime"]["BeginningDateTime"]
            )
            t = datetime.fromisoformat(
                g["umm"]["TemporalExtent"]["RangeDateTime"]["BeginningDateTime"].replace(
                    "Z", "+00:00"
                )
            )
            with tempfile.TemporaryDirectory() as tmp:
                path = earthaccess.download([g], tmp)[0]
                with xr.open_dataset(path) as ds:
                    sub = ds.sel(lat=lat_slice(ds), lon=slice(B.lon_min, B.lon_max)).load()
            sst = sub["sea_surface_temperature"]
            good = sst.where(sub["quality_level"] == 5)
            summarize(
                f"{short_name} (granule {g['meta']['native-id']})",
                (good - 273.15).assign_attrs(units="degC")
                if sst.attrs.get("units", "").lower().startswith("k")
                else good,
                t,
                {
                    "sst_units_in_file": sst.attrs.get("units"),
                    "all_quality_valid_frac": round(float(np.isfinite(sst.values).mean()), 3),
                },
            )
        except Exception as e:  # noqa: BLE001
            print(f"\n## {short_name}\n  error: {type(e).__name__}: {e}")

    # PACE OCI L3M daily BGC (chlor_a), 4 km. Read lazily over HTTPS; the file is global.
    try:
        res = earthaccess.search_data(
            short_name="PACE_OCI_L3M_BGC_NRT", temporal=(now - timedelta(days=5), now)
        )
        daily = [
            r for r in res if ".DAY." in r["meta"]["native-id"] and "4km" in r["meta"]["native-id"]
        ]
        print(f"\nPACE_OCI_L3M_BGC_NRT: {len(res)} granules in 5 days, {len(daily)} daily 4 km")
        if daily:
            g = max(daily, key=lambda r: r["meta"]["native-id"])
            t = datetime.fromisoformat(
                g["umm"]["TemporalExtent"]["RangeDateTime"]["BeginningDateTime"].replace(
                    "Z", "+00:00"
                )
            )
            f = earthaccess.open([g])[0]
            with xr.open_dataset(f, engine="h5netcdf") as ds:
                sub = ds["chlor_a"].sel(lat=lat_slice(ds), lon=slice(B.lon_min, B.lon_max)).load()
            summarize(f"PACE OCI L3M chlor_a ({g['meta']['native-id']})", sub, t)
    except Exception as e:  # noqa: BLE001
        print(f"\n## PACE\n  error: {type(e).__name__}: {e}")


# %% Copernicus Marine: gap-free chlorophyll, sea level
def check_cmems() -> None:
    import copernicusmarine

    for label, dataset_id, variables in [
        (
            "CMEMS gap-free CHL 4 km",
            "cmems_obs-oc_glo_bgc-plankton_nrt_l4-gapfree-multi-4km_P1D",
            ["CHL", "flags"],
        ),
        (
            "CMEMS sea level 0.125°",
            "cmems_obs-sl_glo_phy-ssh_nrt_allsat-l4-duacs-0.125deg_P1D",
            ["adt", "sla", "ugos", "vgos"],
        ),
    ]:
        try:
            ds = copernicusmarine.open_dataset(
                dataset_id=dataset_id,
                variables=variables,
                minimum_longitude=B.lon_min,
                maximum_longitude=B.lon_max,
                minimum_latitude=B.lat_min,
                maximum_latitude=B.lat_max,
                start_datetime=(now - timedelta(days=6)).strftime("%Y-%m-%d"),
            )
            last = ds.isel(time=-1).load()
            t = datetime.fromtimestamp(last.time.values.astype("datetime64[s]").astype(int), tz=UTC)
            summarize(
                f"{label} ({dataset_id})",
                last[variables[0]],
                t,
                {"times_in_window": [str(x)[:10] for x in ds.time.values]},
            )
            if "flags" in last:
                vals, counts = np.unique(
                    last["flags"].values[np.isfinite(last["flags"].values)], return_counts=True
                )
                print(f"  flags values: {dict(zip(vals.tolist(), counts.tolist(), strict=True))}")
                flag_attrs = {k: v for k, v in last["flags"].attrs.items() if "flag" in k}
                print(f"  flags attrs: {flag_attrs}")
        except Exception as e:  # noqa: BLE001
            print(f"\n## {label}\n  error: {type(e).__name__}: {e}")


# %%
if __name__ == "__main__":
    which = set(sys.argv[1:]) or {"nasa", "cmems"}
    if "nasa" in which:
        check_nasa()
    if "cmems" in which:
        check_cmems()
