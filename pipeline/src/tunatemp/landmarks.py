"""Offshore landmarks and depth contours for the app's static layers (ADR-028).

Built once by `notebooks/build_landmarks.py` and committed under `web/public/`, like the land
layer: named seafloor features (`static/landmarks.yaml`), NDBC buoy positions, and depth contours
in fathoms from ETOPO 2022. Not part of the hourly run.

Elevation grids here are ETOPO-style: metres, positive up (sea floor negative), rows by ascending
latitude, columns by ascending longitude.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from typing import Any

import numpy as np

from tunatemp.fronts import simplify

M_PER_FATHOM = 1.8288
KM_PER_DEG_LAT = 110.57
# Kinds whose label belongs on the shallowest point nearby (gazetteer positions are often
# rounded to the arc-minute, ~1.5 km, and some are the feature's centre, not its top).
PEAK_KINDS = {"bank", "seamount", "shoal", "knoll"}
# NDBC station types that are moored offshore (not piers or tide gauges). `usv`: NDBC lists
# 46012 (Half Moon Bay) as an uncrewed surface vehicle holding the buoy's position.
BUOY_TYPES = {"buoy", "usv", "dart"}


def _km_per_deg_lon(lat: float) -> float:
    return 111.32 * math.cos(math.radians(lat))


def depth_contours(
    elev_m: np.ndarray,
    lon: np.ndarray,
    lat: np.ndarray,
    levels_fm: list[float],
    major_fm: set[float] | frozenset[float] = frozenset(),
    min_length_km: float = 3.0,
    smooth_cells: float = 1.0,
) -> list[dict[str, Any]]:
    """Depth contours, one MultiLineString feature per level (fathoms).

    The grid is lightly smoothed (Gaussian σ = `smooth_cells`) so lines don't follow single-cell
    noise; pieces shorter than `min_length_km` (specks around lone pinnacles or holes) are dropped.
    Properties: `depth_fm`, `depth_m`, `major`.
    """
    from scipy import ndimage
    from skimage.measure import find_contours

    depth = -np.asarray(elev_m, float)
    if smooth_cells > 0:
        depth = ndimage.gaussian_filter(depth, smooth_cells, mode="nearest")
    dlon = float(np.mean(np.diff(lon)))
    dlat = float(np.mean(np.diff(lat)))
    features = []
    for fm in levels_fm:
        lines = []
        for c in find_contours(depth, fm * M_PER_FATHOM):
            rc = np.asarray(c)
            if len(rc) < 2:
                continue
            xy = np.column_stack([lon[0] + rc[:, 1] * dlon, lat[0] + rc[:, 0] * dlat])
            dy = np.diff(xy[:, 1]) * KM_PER_DEG_LAT
            dx = np.diff(xy[:, 0]) * _km_per_deg_lon(float(xy[:, 1].mean()))
            if np.hypot(dx, dy).sum() < min_length_km:
                continue
            xy = simplify(xy, 0.3 * abs(dlat))
            lines.append([[round(float(x), 4), round(float(y), 4)] for x, y in xy])
        if lines:
            features.append(
                {
                    "type": "Feature",
                    "geometry": {"type": "MultiLineString", "coordinates": lines},
                    "properties": {
                        "depth_fm": fm,
                        "depth_m": round(fm * M_PER_FATHOM, 1),
                        "major": fm in major_fm,
                    },
                }
            )
    return features


def _window(lon: np.ndarray, lat: np.ndarray, x: float, y: float, radius_km: float):
    """Row/col slices and a disc mask for cells within `radius_km` of (x, y)."""
    rlat = radius_km / KM_PER_DEG_LAT
    rlon = radius_km / _km_per_deg_lon(y)
    i0, i1 = np.searchsorted(lat, [y - rlat, y + rlat])
    j0, j1 = np.searchsorted(lon, [x - rlon, x + rlon])
    sl = (slice(int(i0), int(i1)), slice(int(j0), int(j1)))
    gx, gy = np.meshgrid(lon[sl[1]], lat[sl[0]])
    d = np.hypot((gx - x) * _km_per_deg_lon(y), (gy - y) * KM_PER_DEG_LAT)
    return sl, d <= radius_km


def shallowest_near(
    elev_m: np.ndarray, lon: np.ndarray, lat: np.ndarray, x: float, y: float, radius_km: float
) -> tuple[float, float, float] | None:
    """(lon, lat, depth_m) of the shallowest sea cell within `radius_km` of (x, y), or None."""
    sl, disc = _window(lon, lat, x, y, radius_km)
    z = np.where(disc & (elev_m[sl] < 0), elev_m[sl], -np.inf)
    if not np.isfinite(z).any():
        return None
    i, j = np.unravel_index(int(np.argmax(z)), z.shape)
    return float(lon[sl[1]][j]), float(lat[sl[0]][i]), float(-z[i, j])


def depth_at(elev_m: np.ndarray, lon: np.ndarray, lat: np.ndarray, x: float, y: float) -> float:
    """Water depth (m, positive) at the nearest cell; NaN on land or outside the grid."""
    if not (lon[0] <= x <= lon[-1] and lat[0] <= y <= lat[-1]):
        return math.nan
    i = int(np.abs(lat - y).argmin())
    j = int(np.abs(lon - x).argmin())
    z = float(elev_m[i, j])
    return -z if z < 0 else math.nan


def ndbc_buoys(xml_text: str, bbox: list[float]) -> list[dict[str, Any]]:
    """Moored stations from NDBC `activestations.xml` inside bbox [w, s, e, n].

    Keeps buoy-type stations only (no piers, tide gauges or shore met stations) and drops
    duplicates at one position (NDBC lists some buoys twice, e.g. a 7-digit deployment ID beside
    the 5-digit station), preferring the 5-character station ID.
    """
    w, s, e, n = bbox
    out: dict[tuple[float, float], dict[str, Any]] = {}
    for st in ET.fromstring(xml_text).iter("station"):
        if st.get("type") not in BUOY_TYPES:
            continue
        x, y = float(st.get("lon", "nan")), float(st.get("lat", "nan"))
        if not (w <= x <= e and s <= y <= n):
            continue
        sid = st.get("id", "")
        b = {
            "id": sid.upper(),
            "name": _buoy_name(st.get("name", "")),
            "owner": st.get("owner", ""),
            "lon": x,
            "lat": y,
            "met": st.get("met") == "y",
            "currents": st.get("currents") == "y",
        }
        key = (round(x, 3), round(y, 3))
        prev = out.get(key)
        if prev is None or (len(sid) == 5 and len(prev["id"]) != 5):
            out[key] = b
    return sorted(out.values(), key=lambda b: b["id"])


def _buoy_name(raw: str) -> str:
    """'BODEGA BAY - 48NM NW of San Francisco, CA' → 'Bodega Bay';
    'Point Reyes, CA (029)' → 'Point Reyes'; codes with digits ('MBM1') stay as they are."""
    name = raw.split(" - ")[0].split(",")[0].strip()
    return name.title() if name.isupper() and not any(c.isdigit() for c in name) else name


def point_feature(x: float, y: float, props: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [round(x, 4), round(y, 4)]},
        "properties": props,
    }


def seafloor_feature(
    item: dict[str, Any],
    elev_m: np.ndarray,
    lon: np.ndarray,
    lat: np.ndarray,
    snap_km: float,
) -> dict[str, Any]:
    """A named feature from `landmarks.yaml` as a GeoJSON point.

    Peaks (banks, seamounts, shoals, knolls) move to the shallowest point within `snap_km`
    (or the item's own `snap_km`; 0 keeps the given position) and carry `depth_m` = their top.
    """
    x, y = float(item["lon"]), float(item["lat"])
    kind = item["kind"]
    props: dict[str, Any] = {"name": item["name"], "kind": kind, "rank": int(item.get("rank", 2))}
    r = float(item.get("snap_km", snap_km))
    if kind in PEAK_KINDS and r > 0:
        top = shallowest_near(elev_m, lon, lat, x, y, r)
        if top is not None:
            x, y, d = top
            props["depth_m"] = round(d)
    if item.get("note"):
        props["note"] = item["note"]
    return point_feature(x, y, props)
