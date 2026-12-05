"""Build the app's landmark layers (ADR-028):

- `web/public/landmarks.geojson`: named seafloor features from `static/landmarks.yaml` (banks and
  seamounts moved onto their shallowest point, with its depth) and NDBC buoy positions (from
  `activestations.xml`, with the water depth there and the station page link).
- `web/public/depth.geojson`: depth contours in fathoms (config `landmarks.depth_fm`) from ETOPO
  2022 15″ (CoastWatch ERDDAP `ETOPO_2022_v1_15s`).

Run once (and after editing landmarks.yaml or the bbox) and commit the outputs:

    uv run python notebooks/build_landmarks.py [--out ../web/public]

Downloads are cached in `pipeline/cache/`; delete `ndbc_activestations.xml` there to pick up
buoys that were added or moved.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import httpx
import numpy as np
import xarray as xr
import yaml

from tunatemp.config import load_config
from tunatemp.grid import STATIC_DIR, cache_dir
from tunatemp.landmarks import (
    depth_at,
    depth_contours,
    ndbc_buoys,
    point_feature,
    seafloor_feature,
)

ERDDAP = ["https://coastwatch.pfeg.noaa.gov/erddap", "https://upwell.pfeg.noaa.gov/erddap"]
ETOPO_ID = "ETOPO_2022_v1_15s"
NDBC_STATIONS = "https://www.ndbc.noaa.gov/activestations.xml"
NDBC_PAGE = "https://www.ndbc.noaa.gov/station_page.php?station="
UA = {"User-Agent": "tunatemp"}


def fetch_etopo(w: float, s: float, e: float, n: float) -> xr.DataArray:
    cached = cache_dir() / f"etopo2022_15s_{w}_{s}_{e}_{n}.nc"
    if not cached.exists():
        q = f"z[({s}):1:({n})][({w}):1:({e})]"
        last: Exception | None = None
        for host in ERDDAP:
            url = f"{host}/griddap/{ETOPO_ID}.nc?{q}"
            try:
                r = httpx.get(url, timeout=300, headers=UA, follow_redirects=True)
                r.raise_for_status()
                break
            except httpx.HTTPError as err:
                print(f"{host}: {err}")
                last = err
        else:
            raise RuntimeError("every ERDDAP host failed") from last
        cached.write_bytes(r.content)
    z = xr.open_dataset(cached)["z"].load()
    return z.sortby("latitude").sortby("longitude")


def fetch_stations() -> str:
    cached = cache_dir() / "ndbc_activestations.xml"
    if not cached.exists():
        r = httpx.get(NDBC_STATIONS, timeout=60, headers=UA)
        r.raise_for_status()
        cached.write_text(r.text)
    return cached.read_text()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path(__file__).parents[2] / "web" / "public")
    args = ap.parse_args()
    cfg = load_config()
    lm = cfg["landmarks"]
    m = float(lm["margin_deg"])
    b = cfg.bbox
    w, s, e, n = b.lon_min - m, b.lat_min - m, b.lon_max + m, b.lat_max + m
    z = fetch_etopo(w, s, e, n)
    lon, lat, elev = z["longitude"].values, z["latitude"].values, z.values.astype(float)
    print(f"ETOPO {elev.shape}, {lat[0]:.3f}–{lat[-1]:.3f} N, {lon[0]:.3f}–{lon[-1]:.3f} E")

    features = []
    items = yaml.safe_load((STATIC_DIR / "landmarks.yaml").read_text())["features"]
    for it in items:
        f = seafloor_feature(it, elev, lon, lat, float(lm["snap_km"]))
        features.append(f)
        p = f["properties"]
        moved = np.hypot(
            (f["geometry"]["coordinates"][0] - it["lon"]) * 111.32 * np.cos(np.radians(it["lat"])),
            (f["geometry"]["coordinates"][1] - it["lat"]) * 110.57,
        )
        depth = f"top {p['depth_m']} m ({p['depth_m'] / 1.8288:.0f} fm)" if "depth_m" in p else ""
        print(f"  {p['kind']:<10} {p['name']:<22} moved {moved:4.1f} km  {depth}")
    for st in ndbc_buoys(fetch_stations(), [w, s, e, n]):
        d = depth_at(elev, lon, lat, st["lon"], st["lat"])
        props = {
            "name": st["name"],
            "kind": "buoy",
            "rank": 1,
            "id": st["id"],
            "owner": st["owner"],
            "url": NDBC_PAGE + st["id"].lower(),
        }
        if np.isfinite(d):
            props["depth_m"] = round(d)
        features.append(point_feature(st["lon"], st["lat"], props))
        print(f"  buoy       {st['id']:<6} {st['name']:<22} {st['owner']:<10} depth {d:.0f} m")

    attribution = {
        "landmarks": "Names: IHO-IOC GEBCO Gazetteer / ACUNS via Marine Regions, USGS GNIS; "
        "buoys: NOAA NDBC; depths: NOAA ETOPO 2022",
        "depth": "NOAA NCEI ETOPO 2022 (15 arc-second)",
    }
    out = {"type": "FeatureCollection", "properties": {"source": attribution["landmarks"]}}
    out["features"] = features
    text = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    (args.out / "landmarks.geojson").write_text(text)

    contours = depth_contours(
        elev, lon, lat, [float(v) for v in lm["depth_fm"]], {float(v) for v in lm["major_fm"]}
    )
    depth = {
        "type": "FeatureCollection",
        "properties": {"source": attribution["depth"]},
        "features": contours,
    }
    p = args.out / "depth.geojson"
    p.write_text(json.dumps(depth, separators=(",", ":")))
    nlines = sum(len(f["geometry"]["coordinates"]) for f in contours)
    print(f"{len(features)} landmarks; {nlines} contour lines, {p.stat().st_size / 1e3:.0f} KB")


if __name__ == "__main__":
    main()
