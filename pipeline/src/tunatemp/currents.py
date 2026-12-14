"""HF radar surface currents: quality control, the 25-hour tidal mean, and arrow features.

Works on (time, lat, lon) arrays of eastward/northward velocity (m/s) on the HFRNet grid,
latitude ascending. NaN = no total vector for that cell and hour.
"""

from __future__ import annotations

import math
import warnings
from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass(frozen=True)
class CurrentParams:
    max_speed: float = 1.5  # m/s; faster vectors are dropped
    neighbor_max_diff: float = 0.4  # m/s; vector difference from the neighbours' median
    min_neighbors: int = 2  # cells with fewer valid neighbours (of 8) are dropped as isolated
    mean_hours: int = 25
    mean_min_hours: int = 18  # a 25 h mean needs at least this many hours at the cell
    newest_min_frac: float = 0.6  # newest hour must hold this share of the median vector count
    max_age_h: float = 12.0  # a newest hour older than this (before the run) = feed stalled

    @classmethod
    def from_config(cls, raw: dict[str, Any]) -> CurrentParams:
        c = raw.get("currents") or {}
        return cls(
            max_speed=float(c.get("max_speed_m_s", cls.max_speed)),
            neighbor_max_diff=float(c.get("neighbor_max_diff_m_s", cls.neighbor_max_diff)),
            min_neighbors=int(c.get("min_neighbors", cls.min_neighbors)),
            mean_hours=int(c.get("mean_hours", cls.mean_hours)),
            mean_min_hours=int(c.get("mean_min_hours", cls.mean_min_hours)),
            newest_min_frac=float(c.get("newest_min_frac", cls.newest_min_frac)),
            max_age_h=float(c.get("max_age_h", cls.max_age_h)),
        )

    @property
    def fetch_hours(self) -> int:
        """Hours to fetch before the run: a full mean window behind a newest hour as old as
        `max_age_h` (fetching only `mean_hours + 6` thinned the mean as the feed fell behind, and
        emptied it 2026-12-13 19Z, 14 h into an HFRNet outage)."""
        return self.mean_hours + math.ceil(self.max_age_h) + 1


def newest_full_hour(counts: np.ndarray, min_frac: float) -> int:
    """Index of the newest hour whose vector count is at least `min_frac` × the median count of
    the hours that have any vectors; -1 if no hour has vectors. NDBC publishes an hour while radar
    sites are still reporting (2026-12-05 04Z: 02Z had 750 vectors, the hours before ~2,500), so
    the newest hour can be a sparse first look."""
    counts = np.asarray(counts)
    has = np.nonzero(counts > 0)[0]
    if has.size == 0:
        return -1
    floor = min_frac * float(np.median(counts[has]))
    full = has[counts[has] >= floor]
    return int(full[-1]) if full.size else int(has[-1])


def _neighbours(a: np.ndarray) -> np.ndarray:
    """The 8 neighbours of every cell of a 2-D array, stacked on axis 0 (NaN off the edge)."""
    p = np.pad(a, 1, constant_values=np.nan)
    h, w = a.shape
    return np.stack(
        [
            p[1 + di : 1 + di + h, 1 + dj : 1 + dj + w]
            for di in (-1, 0, 1)
            for dj in (-1, 0, 1)
            if (di, dj) != (0, 0)
        ]
    )


def qc_hour(u: np.ndarray, v: np.ndarray, p: CurrentParams) -> np.ndarray:
    """Mask (True = keep) for one hour's 2-D u/v field.

    Drops vectors faster than `max_speed`, isolated vectors (fewer than `min_neighbors` valid
    neighbours), and vectors that differ from the median of their neighbours by more than
    `neighbor_max_diff` (spikes, e.g. at the edge of a radar's coverage).
    """
    ok = np.isfinite(u) & np.isfinite(v) & (np.hypot(u, v) <= p.max_speed)
    uu, vv = np.where(ok, u, np.nan), np.where(ok, v, np.nan)
    nu, nv = _neighbours(uu), _neighbours(vv)
    count = np.isfinite(nu).sum(axis=0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN neighbourhoods
        mu, mv = np.nanmedian(nu, axis=0), np.nanmedian(nv, axis=0)
    diff = np.hypot(uu - mu, vv - mv)
    return ok & (count >= p.min_neighbors) & (diff <= p.neighbor_max_diff)


def qc(u: np.ndarray, v: np.ndarray, p: CurrentParams) -> tuple[np.ndarray, np.ndarray]:
    """QC every hour of (time, lat, lon) arrays; rejected cells become NaN."""
    keep = np.stack([qc_hour(u[t], v[t], p) for t in range(u.shape[0])])
    return np.where(keep, u, np.nan), np.where(keep, v, np.nan)


def tidal_mean(
    u: np.ndarray, v: np.ndarray, min_hours: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Mean over the time axis (the caller passes the 25 hours), where a cell has at least
    `min_hours` valid hours. A 25 h mean removes most of the M2/S2 and K1/O1 tides; with
    gaps it is only approximately tide-free, hence the minimum."""
    n = np.isfinite(u).sum(axis=0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # cells with no valid hour
        mu, mv = np.nanmean(u, axis=0), np.nanmean(v, axis=0)
    keep = n >= min_hours
    return np.where(keep, mu, np.nan), np.where(keep, mv, np.nan), n


def thin_level(shape: tuple[int, int], coarser: int = 0) -> np.ndarray:
    """Per-cell thinning level for zoomed-out maps: 2 on every 4th row and column, 1 on every
    2nd, else 0. The app shows levels ≥ 2 when zoomed out, ≥ 1 in between, all when close.

    The tiers suit the 6 km HF radar grid. For a grid 2^k times coarser pass `coarser=k`: levels
    shift up by k (capped at 2), so arrows stay about as far apart on screen."""
    i = np.arange(shape[0])[:, None]
    j = np.arange(shape[1])[None, :]
    lvl = np.zeros(shape, np.int8)
    lvl[(i % 2 == 0) & (j % 2 == 0)] = 1
    lvl[(i % 4 == 0) & (j % 4 == 0)] = 2
    return np.minimum(lvl + coarser, 2).astype(np.int8)


def arrow_features(
    lon: np.ndarray,
    lat: np.ndarray,
    u: np.ndarray,
    v: np.ndarray,
    hours: np.ndarray | None = None,
    coarser: int = 0,
) -> list[dict[str, Any]]:
    """GeoJSON Point features, one per valid cell: `speed_m_s`, `dir_deg` (direction the water
    flows toward, clockwise from north), `z` (thinning level) and, for a mean, `hours`."""
    lvl = thin_level(u.shape, coarser)
    speed = np.hypot(u, v)
    direction = np.degrees(np.arctan2(u, v)) % 360
    feats = []
    for i, j in zip(*np.nonzero(np.isfinite(speed)), strict=True):
        props: dict[str, Any] = {
            "speed_m_s": round(float(speed[i, j]), 3),
            "dir_deg": int(round(float(direction[i, j]))) % 360,
            "z": int(lvl[i, j]),
        }
        if hours is not None:
            props["hours"] = int(hours[i, j])
        feats.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [round(float(lon[j]), 4), round(float(lat[i]), 4)],
                },
                "properties": props,
            }
        )
    return feats
