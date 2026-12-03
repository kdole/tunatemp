"""Small geometry helpers on lon/lat grids."""

from __future__ import annotations

import numpy as np


def in_polygons(lon: np.ndarray, lat: np.ndarray, polygons: list[list[list[float]]]) -> np.ndarray:
    """Boolean grid (lat × lon) that is True inside any of `polygons` ([lon, lat] rings)."""
    x, y = np.meshgrid(np.asarray(lon, float), np.asarray(lat, float))
    inside = np.zeros(x.shape, dtype=bool)
    for poly in polygons:
        inside |= _in_polygon(x, y, np.asarray(poly, dtype=float))
    return inside


def _in_polygon(x: np.ndarray, y: np.ndarray, ring: np.ndarray) -> np.ndarray:
    """Even-odd ray casting, vectorized over points; `ring` is (n, 2) lon/lat, open or closed."""
    inside = np.zeros(x.shape, dtype=bool)
    x0, y0 = ring[-1]
    for x1, y1 in ring:
        crosses = (y1 > y) != (y0 > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            x_at_y = x1 + (y - y1) * (x0 - x1) / (y0 - y1)
        inside ^= crosses & (x < x_at_y)
        x0, y0 = x1, y1
    return inside


def excluded_water(lon: np.ndarray, lat: np.ndarray, cfg) -> np.ndarray:
    """True where config `region.exclude_water` says the water isn't ocean (e.g. SF Bay)."""
    polys = [w["polygon"] for w in cfg["region"].get("exclude_water", [])]
    return in_polygons(lon, lat, polys) if polys else np.zeros((len(lat), len(lon)), bool)
