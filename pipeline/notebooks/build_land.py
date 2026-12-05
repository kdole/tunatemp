"""Build the app's land layer (`web/public/land.geojson`) from OpenStreetMap coastlines (ADR-027).

The base map (OpenFreeMap positron) draws land as its background, so there is no land shape to
put over the data. This script fetches `natural=coastline` ways for the configured bbox from
Overpass, polygonizes them with the bbox edge, keeps the faces on the coastline's left (OSM
convention: land on the left), simplifies to ~10 m, adds the inland water the app hides data
under (`inland_water`) and writes rounded GeoJSON. Run once per bbox
and commit the output:

    uv run python notebooks/build_land.py [--out ../web/public/land.geojson]

Data © OpenStreetMap contributors (ODbL), the same source the base map credits.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import httpx
import numpy as np
import shapely
from shapely.geometry import LineString, Point, box, mapping
from shapely.ops import polygonize, unary_union

from tunatemp.config import load_config
from tunatemp.grid import cache_dir

OVERPASS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
MARGIN_DEG = 0.05  # land a little past the bbox so the data's edge never shows a seam
SIMPLIFY_DEG = 0.0001  # ~10 m; finer than the display grid by 100×
EPS = 1e-6  # offset (deg) from a coastline segment to sample its land / sea side
ROUND = 5  # ~1 m
# Inland water: sea reached only through a mouth narrower than 2 × this (Tomales Bay, Drakes
# Estero, Bolinas Lagoon, harbours, sloughs). The app paints it as plain water over the data.
MOUTH_RADIUS_KM = 0.4
# A cut-off piece reaching further than this from the open ocean is a bay or lagoon (all of it is
# inland water); shallower pieces are coves on the open coast and stay sea.
INLAND_DEPTH_KM = 0.5


def fetch_coastlines(b: tuple[float, float, float, float]) -> list[LineString]:
    w, s, e, n = b
    q = f'[out:json][timeout:180];way["natural"="coastline"]({s},{w},{n},{e});out geom;'
    cached = cache_dir() / f"osm_coastline_{w}_{s}_{e}_{n}.json"
    if cached.exists():
        return _lines(json.loads(cached.read_text()))
    last: Exception | None = None
    for url in OVERPASS:
        try:
            r = httpx.post(url, data={"data": q}, timeout=240, headers={"User-Agent": "tunatemp"})
            r.raise_for_status()
            break
        except httpx.HTTPError as e:
            print(f"{url}: {e}")
            last = e
    else:
        raise RuntimeError("every Overpass server failed") from last
    cached.write_text(r.text)
    return _lines(r.json())


def _lines(osm: dict) -> list[LineString]:
    ways = [el for el in osm["elements"] if el["type"] == "way"]
    return [LineString([(p["lon"], p["lat"]) for p in w["geometry"]]) for w in ways]


def land_polygons(lines: list[LineString], frame) -> shapely.MultiPolygon:
    """Faces of (coastlines ∪ frame edge) inside `frame`, kept where the coastline's left is."""
    noded = unary_union([ln.intersection(frame) for ln in lines] + [frame.boundary])
    faces = list(polygonize(noded))
    left: list[Point] = []
    right: list[Point] = []
    for ln in lines:
        c = list(ln.coords)
        for (x0, y0), (x1, y1) in zip(c, c[1:], strict=False):
            dx, dy = x1 - x0, y1 - y0
            d = (dx * dx + dy * dy) ** 0.5
            if d == 0:
                continue
            mx, my = (x0 + x1) / 2, (y0 + y1) / 2
            if not frame.contains(Point(mx, my)):
                continue
            nx, ny = -dy / d * EPS, dx / d * EPS
            left.append(Point(mx + nx, my + ny))
            right.append(Point(mx - nx, my - ny))
    tree_l, tree_r = shapely.STRtree(left), shapely.STRtree(right)
    land = []
    for f in faces:
        n_l = len(tree_l.query(f, predicate="contains"))
        n_r = len(tree_r.query(f, predicate="contains"))
        if n_l > n_r:
            land.append(f)
    return unary_union(land)


def inland_water(
    land, frame, radius_km: float = MOUTH_RADIUS_KM, depth_km: float = INLAND_DEPTH_KM
):
    """Bays and lagoons: sea (frame minus land) that a morphological opening of `radius_km` cuts
    off from the open ocean, keeping each cut-off piece whole if any of it lies more than
    `depth_km` from the ocean. Whole pieces, because distance across land is meaningless: a
    lagoon behind a sandspit (Bolinas, Bodega Harbor) is close to the ocean but not part of it."""
    lat0 = (frame.bounds[1] + frame.bounds[3]) / 2
    k = np.array([111.32 * math.cos(math.radians(lat0)), 110.57])  # km per degree (lon, lat)
    sea = shapely.transform(frame.difference(land), lambda c: c * k)
    opened = sea.buffer(-radius_km).buffer(radius_km)
    ocean = max(getattr(opened, "geoms", [opened]), key=lambda p: p.area)
    near = ocean.buffer(depth_km)
    shapely.prepare(near)
    rest = sea.difference(ocean)
    pieces = [p for p in getattr(rest, "geoms", [rest]) if not near.contains(p)]
    return shapely.transform(unary_union(pieces), lambda c: c / k)


def rounded(geom) -> dict:
    # RFC 7946 winding (outer rings counter-clockwise): MapLibre sorts rings into polygons and
    # holes by winding, so mixed windings turn islands into holes and holes into land.
    g = mapping(shapely.orient_polygons(shapely.set_precision(geom, 10**-ROUND)))

    def r(x):
        return (
            [r(v) for v in x] if isinstance(x[0], (list, tuple)) else [round(v, ROUND) for v in x]
        )

    return {"type": g["type"], "coordinates": r(g["coordinates"])}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--out", default=str(Path(__file__).resolve().parents[2] / "web/public/land.geojson")
    )
    args = ap.parse_args()
    b = load_config().bbox
    frame_b = (
        b.lon_min - MARGIN_DEG,
        b.lat_min - MARGIN_DEG,
        b.lon_max + MARGIN_DEG,
        b.lat_max + MARGIN_DEG,
    )
    lines = fetch_coastlines(frame_b)
    print(f"{len(lines)} coastline ways")
    land = land_polygons(lines, box(*frame_b))
    land = land.simplify(SIMPLIFY_DEG, preserve_topology=True)
    parts = list(getattr(land, "geoms", [land]))
    print(f"{len(parts)} land polygons (largest {max(p.area for p in parts):.3f} deg²)")
    water = inland_water(land, box(*frame_b))
    print(f"{len(getattr(water, 'geoms', [water]))} inland water polygons")
    fc = {
        "type": "FeatureCollection",
        "attribution": "© OpenStreetMap contributors (ODbL)",
        "features": [
            {"type": "Feature", "properties": {"kind": "land"}, "geometry": rounded(land)},
            {"type": "Feature", "properties": {"kind": "inland_water"}, "geometry": rounded(water)},
        ],
    }
    out = Path(args.out)
    out.write_text(json.dumps(fc, separators=(",", ":")))
    print(f"wrote {out} ({out.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
