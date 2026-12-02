# %% [markdown]
# # Phase 0 — check data sources for the region
# Percent-format script: run it top to bottom (`uv run python notebooks/phase0_sources.py`)
# or cell by cell in VS Code / Jupyter. Results go in docs/data-sources.md.
#
# For each ERDDAP candidate: metadata (variables, lat direction, 0..360 lon), how far behind
# real time the newest timestep is, and a real download of the latest timestep for our bbox.

# %%
from __future__ import annotations

import sys
from datetime import UTC, datetime

import numpy as np

from tunatemp.config import load_config
from tunatemp.sources import erddap

CW = "https://coastwatch.noaa.gov/erddap"
WC = "https://coastwatch.pfeg.noaa.gov/erddap"

# (label, server, dataset id, variable)
CANDIDATES = [
    ("SST GOES-18 ACSPO hourly", WC, "goes_west", "sea_surface_temperature"),
    ("SST ACSPO L3S-LEO daily NRT", WC, "noaacwLEOACSPOSSTL3SnrtCDaily", "sea_surface_temperature"),
    ("SST MUR v4.1", WC, "jplMURSST41", "analysed_sst"),
    ("SST Geo-Polar Blended D+N", CW, "noaacwBLENDEDsstDNDaily", "analysed_sst"),
    ("Chl NOAA-20 VIIRS L3 4km NRT", CW, "noaacwN20VIIRSchlaDaily", "chlor_a"),
    ("Chl S-3A OLCI L3 4km NRT", CW, "noaacwS3AOLCIchlaDaily", "chlor_a"),
    ("Chl S-3B OLCI L3 4km NRT", CW, "noaacwS3BOLCIchlaDaily", "chlor_a"),
    ("Chl DINEOF gap-filled NRT (S-NPP)", CW, "noaacwNPPN20VIIRSDINEOFDaily", "chlor_a"),
    ("HF radar 6 km", WC, "ucsdHfrW6", "water_u"),
    ("HF radar 2 km", WC, "ucsdHfrW2", "water_u"),
]

cfg = load_config()
now = datetime.now(UTC)


# %%
def check(label: str, server: str, dataset_id: str, var: str, download: bool = True) -> dict:
    out: dict = {"label": label, "id": dataset_id}
    try:
        info = erddap.fetch_info(server, dataset_id)
    except Exception as e:  # noqa: BLE001 — report and move on, one source never blocks others
        return out | {"error": f"info: {e}"}
    if var not in info.variables:
        out["note"] = f"no '{var}'; variables: {sorted(info.variables)}"
        var = next(iter(info.variables))
    lat = info.dim(erddap.LAT_NAMES)
    end = info.time_coverage_end
    out |= {
        "var": var,
        "dims": info.variables[var],
        "lat_desc": lat.descending if lat else None,
        "lon360": info.lon360,
        "newest": end.isoformat() if end else None,
        "behind_h": round((now - end).total_seconds() / 3600, 1) if end else None,
    }
    if download:
        try:
            ds = erddap.fetch_subset(info, [var], cfg.bbox)
            a = ds[var].squeeze().values
            finite = np.isfinite(a)
            out |= {
                "shape": a.shape,
                "valid_frac": round(float(finite.mean()), 3),
                "range": (round(float(np.nanmin(a)), 3), round(float(np.nanmax(a)), 3))
                if finite.any()
                else None,
                "units": ds[var].attrs.get("units"),
            }
        except Exception as e:  # noqa: BLE001
            out["error"] = f"download: {e}"
    return out


# %%
if __name__ == "__main__":
    only = set(sys.argv[1:])
    for c in CANDIDATES:
        if only and c[2] not in only:
            continue
        r = check(*c)
        print(f"\n## {r.pop('label')}")
        for k, v in r.items():
            print(f"  {k}: {v}")
