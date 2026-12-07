"""Latest-pass chlorophyll (ADR-033): one PACE OCI overpass, observed pixels only, no compositing
across days or sensors.

Pure numerics, tested on synthetic swaths: the L2 quality mask, swath → display grid, grouping
granules into overpasses, and merging the granules of one overpass. I/O is in `sources/pace.py`.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from scipy.spatial import cKDTree

KM_PER_DEG_LAT = 110.57
KM_PER_DEG_LON_EQ = 111.32


def l2_bad(
    flags: np.ndarray, meanings: str, masks: Sequence[int], use: Sequence[str]
) -> np.ndarray:
    """True where any of the `use` flags is set. `meanings`/`masks` are the file's `l2_flags`
    `flag_meanings` (space-separated) and `flag_masks` (int32, so bit 31 comes in negative).
    Names in `use` that the file doesn't define are ignored."""
    f = np.asarray(flags).astype(np.int64) & 0xFFFFFFFF
    bits = 0
    for name, m in zip(meanings.split(), masks, strict=True):
        if name in use:
            bits |= int(m) & 0xFFFFFFFF
    return (f & bits) != 0


def _km_xy(lon: np.ndarray, lat: np.ndarray, lat0: float) -> np.ndarray:
    """Local equirectangular km around `lat0`: fine for nearest-neighbour over a ~4° bbox."""
    x = np.asarray(lon, float) * KM_PER_DEG_LON_EQ * np.cos(np.deg2rad(lat0))
    y = np.asarray(lat, float) * KM_PER_DEG_LAT
    return np.stack([x.ravel(), y.ravel()], axis=1)


def pixel_spacing_km(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """Per swath pixel, the larger of its along-scan and along-track spacing (km). OCI pixels
    are ~1.2 km at nadir and grow toward the swath edges."""
    lat0 = float(np.nanmean(lat))
    xy = _km_xy(lon, lat, lat0).reshape(*np.shape(lon), 2)

    def step(axis: int) -> np.ndarray:
        d = np.linalg.norm(np.diff(xy, axis=axis), axis=-1)
        if d.shape[axis] == 0:
            return np.full(np.shape(lon), np.nan)
        # Spacing to the next pixel; the last one along the axis repeats its neighbour's.
        last = np.take(d, [-1], axis=axis)
        return np.concatenate([d, last], axis=axis)

    return np.fmax(step(0), step(1))


def swath_to_grid(
    lon: np.ndarray,
    lat: np.ndarray,
    values: np.ndarray,
    spacing_km: np.ndarray,
    grid_lon: np.ndarray,
    grid_lat: np.ndarray,
    max_frac: float = 0.75,
) -> np.ndarray:
    """Swath pixels → (len(grid_lat), len(grid_lon)) by nearest valid pixel.

    A grid cell takes the value of the nearest pixel with a finite value if it lies within
    `max_frac` × that pixel's spacing (0.75 > √½, so a cell inside a block of valid pixels always
    finds one). That fills the grid without holes where the swath is clear, and reaches at most
    ¾ of a pixel past a cloud or swath edge. Pixels with a non-finite value are ignored, so
    cloud is never filled from a clear neighbour farther than that.
    """
    ok = np.isfinite(values) & np.isfinite(lon) & np.isfinite(lat) & np.isfinite(spacing_km)
    out = np.full((len(grid_lat), len(grid_lon)), np.nan)
    if not ok.any():
        return out
    lat0 = float(np.mean(grid_lat))
    tree = cKDTree(_km_xy(lon[ok], lat[ok], lat0))
    glon, glat = np.meshgrid(grid_lon, grid_lat)
    reach = max_frac * float(np.max(spacing_km[ok]))
    dist, idx = tree.query(_km_xy(glon, glat, lat0), distance_upper_bound=reach)
    hit = np.isfinite(dist)
    within = np.zeros_like(hit)
    within[hit] = dist[hit] <= max_frac * spacing_km[ok][idx[hit]]
    flat = out.ravel()
    flat[within] = values[ok][idx[within]]
    return flat.reshape(out.shape)


def group_passes(times: Sequence[np.datetime64], gap_h: float) -> list[list[int]]:
    """Indices of `times` grouped into overpasses, newest first: a granule within `gap_h` of the
    previous one (in time order) belongs to the same overpass. PACE crosses the region on one or
    two consecutive orbits ~95 min apart, around 19–21 UTC (11 AM–1 PM Pacific)."""
    if not len(times):
        return []
    order = sorted(range(len(times)), key=lambda i: times[i])
    gap = np.timedelta64(int(gap_h * 3600), "s")
    groups: list[list[int]] = [[order[0]]]
    for i in order[1:]:
        if times[i] - times[groups[-1][-1]] <= gap:
            groups[-1].append(i)
        else:
            groups.append([i])
    return groups[::-1]


def merge_pass(grids: Sequence[np.ndarray]) -> np.ndarray:
    """Merge the granules of one overpass (log10 chl, NaN = not observed): mean where they
    overlap. Same sensor within ~2 h, so overlaps agree closely; a mean avoids a hard seam where
    one orbit's swath edge (bigger, noisier pixels) meets the next one's."""
    stack = np.stack(grids)
    n = np.isfinite(stack).sum(axis=0)
    total = np.nansum(stack, axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(n > 0, total / n, np.nan)
