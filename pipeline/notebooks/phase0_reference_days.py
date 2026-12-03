# %% [markdown]
# # Phase 0 — pick reference days from the GOES-18 archive
#   uv run python notebooks/phase0_reference_days.py [--start 2025-06-01 --end 2025-10-31]
#
# Downloads GOES-18 ACSPO L3C (`goes_west`) every 3rd hour at 0.04° (every 2nd cell) for the
# season, caches it in pipeline/out/, and scores each UTC day:
#   clear_frac   share of ocean pixels with at least one clear (quality 5) sample that day
#   front_px     pixels on the day's median field with |∇T| above the config threshold
#   front_frac   front_px / clear ocean pixels
# then prints candidates per category and plots them. The chosen days are recorded by hand in
# pipeline/reference_days.yaml (they're a test set, so a person should look at them).

# %%
from __future__ import annotations

import argparse
import warnings
from datetime import date, timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import xarray as xr  # noqa: E402

from tunatemp.config import load_config  # noqa: E402
from tunatemp.sources import erddap  # noqa: E402

WC = "https://coastwatch.pfeg.noaa.gov/erddap"
OUT = Path(__file__).resolve().parents[1] / "out"
cfg = load_config()
B = cfg.bbox
THRESH = cfg["fronts"]["gradient_threshold_c_per_km"]


def month_chunks(start: date, end: date):
    d = start
    while d <= end:
        nxt = (d.replace(day=1) + timedelta(days=32)).replace(day=1)
        yield d, min(end, nxt - timedelta(days=1))
        d = nxt


def fetch_season(start: date, end: date) -> xr.DataArray:
    info = erddap.fetch_info(WC, "goes_west")
    lat = info.dim(erddap.LAT_NAMES)
    parts = []
    for a, b in month_chunks(start, end):
        cache = OUT / f"goes_west_3h_0p04_{a:%Y%m%d}_{b:%Y%m%d}.nc"
        if not cache.exists():
            lat_c = "[(40.35):2:(36.2)]" if lat.descending else "[(36.2):2:(40.35)]"
            q = (
                f"sea_surface_temperature[({a}T00:00:00Z):3:({b}T23:00:00Z)]"
                f"{lat_c}[({B.lon_min}):2:({B.lon_max})]"
            )
            import httpx

            print(f"downloading {a}..{b}", flush=True)
            r = httpx.get(
                erddap.griddap_url(info, q),
                timeout=600,
                follow_redirects=True,
                headers={"User-Agent": erddap.USER_AGENT},
            )
            r.raise_for_status()
            OUT.mkdir(exist_ok=True)
            cache.write_bytes(r.content)
        with xr.open_dataset(cache) as ds:
            parts.append(ds.sea_surface_temperature.load())
    return xr.concat(parts, "time").sortby("latitude")


def gradient_c_per_km(field: np.ndarray, lat: np.ndarray, dlat: float, dlon: float) -> np.ndarray:
    dy_km = dlat * 111.2
    dx_km = dlon * 111.2 * np.cos(np.deg2rad(lat))[:, None]
    gy, gx = np.gradient(field)
    return np.hypot(gx / dx_km, gy / dy_km)


def open_sea_mask(sst: xr.DataArray) -> np.ndarray:
    """MUR's land/sea mask (1 = open sea) sampled onto the GOES grid. Excludes SF Bay, Clear Lake,
    the Delta and reservoirs, which are clear far more often than the ocean and run warm.
    Phase 1 will turn this into the pipeline's proper land mask (grid.py)."""
    info = erddap.fetch_info(WC, "jplMURSST41")
    mur = erddap.fetch_subset(info, ["mask"], B, time="2025-08-01T09:00:00Z").mask.squeeze()
    m = mur.sel(latitude=sst.latitude, longitude=sst.longitude, method="nearest").values
    return m == 1


def score_days(sst: xr.DataArray) -> tuple[pd.DataFrame, dict]:
    from scipy.ndimage import binary_erosion

    from tunatemp.geo import excluded_water

    ocean = (
        open_sea_mask(sst)
        & ~excluded_water(sst.longitude.values, sst.latitude.values, cfg)
        & np.isfinite(sst.values).any(axis=0)
    )
    print(f"open-sea pixels: {ocean.sum()} of {ocean.size}")
    sst = sst.where(ocean)
    lat = sst.latitude.values
    dlat = float(abs(np.diff(lat).mean()))
    dlon = float(abs(np.diff(sst.longitude.values).mean()))
    rows, fields = [], {}
    for day, g in sst.groupby("time.date"):
        v = g.values
        clear_any = np.isfinite(v).any(axis=0) & ocean
        with np.errstate(all="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN (cloudy) pixels
            med = np.nanmedian(v, axis=0) if clear_any.any() else np.full(ocean.shape, np.nan)
        grad = gradient_c_per_km(med, lat, dlat, dlon)
        # Ignore the ring of pixels along cloud and coast edges, where partly cloudy pixels
        # make spurious gradients.
        interior = binary_erosion(clear_any, structure=np.ones((3, 3)))
        fpx = int(np.sum((grad > THRESH) & interior))
        rows.append(
            {
                "date": pd.Timestamp(day),
                "samples": v.shape[0],
                "clear_frac": clear_any.sum() / ocean.sum(),
                "front_px": fpx,
                "front_frac": fpx / max(clear_any.sum(), 1),
                "sst_median_c": float(np.nanmedian(med)) if clear_any.any() else np.nan,
            }
        )
        fields[pd.Timestamp(day)] = np.where(ocean, med, np.nan)
    return pd.DataFrame(rows).set_index("date"), fields


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--start", default="2025-06-01")
    p.add_argument("--end", default="2025-10-31")
    p.add_argument("--days", help="plot the days listed in this YAML (reference_days.yaml)")
    a = p.parse_args()
    sst = fetch_season(date.fromisoformat(a.start), date.fromisoformat(a.end))
    df, fields = score_days(sst)
    pd.set_option("display.width", 140)
    print(f"\n{len(df)} days; samples/day median {df.samples.median():.0f}")
    print(df.describe().round(3).to_string())

    clear = df[df.clear_frac >= 0.8].sort_values("front_px", ascending=False)
    marine = df[(df.clear_frac >= 0.3) & (df.clear_frac <= 0.6)].sort_values(
        "front_frac", ascending=False
    )
    cloudy = df[df.clear_frac < 0.2].sort_values("clear_frac")
    for name, sub in [
        ("CLEAR (≥80%), most front pixels", clear),
        ("MARINE LAYER (30–60% clear), strongest fronts", marine),
        ("MOSTLY CLOUD (<20% clear)", cloudy),
    ]:
        print(f"\n## {name}: {len(sub)} days")
        print(sub.head(8).round(3).to_string())

    # Monthly view of clear fraction, to see the marine-layer season.
    print("\n## clear_frac by month (median)")
    print(df.clear_frac.groupby(df.index.month).median().round(2).to_string())

    picks = list(clear.index[:3]) + list(marine.index[:3]) + list(cloudy.index[:2])
    if a.days:
        import yaml

        with open(a.days) as f:
            picks = [pd.Timestamp(d["date"]) for d in yaml.safe_load(f)["days"]]
    ncol = 4 if len(picks) > 6 else 3
    fig, axs = plt.subplots(2, ncol, figsize=(4 * ncol, 9), constrained_layout=True)
    lo, hi = ((f - 32) / 1.8 for f in cfg["display"]["sst_range_f_by_month"][7])  # Aug
    for ax, d in zip(axs.flat, picks, strict=False):
        m = ax.pcolormesh(
            sst.longitude,
            sst.latitude,
            fields[d],
            cmap="turbo",
            vmin=lo,
            vmax=hi,
            shading="nearest",
        )
        r = df.loc[d]
        ax.set_title(f"{d:%Y-%m-%d}  clear {r.clear_frac:.0%}  fronts {r.front_px}", fontsize=9)
        ax.set_aspect(1 / np.cos(np.deg2rad(38.3)))
        ax.set_facecolor("#d9d4c7")
    fig.colorbar(m, ax=axs, shrink=0.6, label="°C (daily median of 3-hourly clear samples)")
    name = "reference_days" if a.days else f"reference_day_candidates_{a.start}_{a.end}"
    path = OUT / f"{name}.png"
    fig.savefig(path, dpi=70)
    df.to_csv(OUT / f"reference_day_scores_{a.start}_{a.end}.csv")
    print(f"\n{path}")


if __name__ == "__main__":
    main()
