"""Small geometry helpers on lon/lat grids."""

from __future__ import annotations

import numpy as np
from matplotlib.path import Path


def in_polygons(lon: np.ndarray, lat: np.ndarray, polygons: list[list[list[float]]]) -> np.ndarray:
    """Boolean grid (lat × lon) that is True inside any of `polygons` ([lon, lat] rings)."""
    lon2, lat2 = np.meshgrid(lon, lat)
    pts = np.column_stack([lon2.ravel(), lat2.ravel()])
    inside = np.zeros(pts.shape[0], dtype=bool)
    for poly in polygons:
        inside |= Path(np.asarray(poly, dtype=float)).contains_points(pts)
    return inside.reshape(lat2.shape)


def excluded_water(lon: np.ndarray, lat: np.ndarray, cfg) -> np.ndarray:
    """True where config `region.exclude_water` says the water isn't ocean (e.g. SF Bay)."""
    polys = [w["polygon"] for w in cfg["region"].get("exclude_water", [])]
    return in_polygons(lon, lat, polys) if polys else np.zeros((len(lat), len(lon)), bool)
