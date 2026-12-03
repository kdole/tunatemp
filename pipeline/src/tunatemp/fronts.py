"""Temperature breaks (fronts) and isotherms from an SST composite on the analysis grid
(PLAN Phase 3, ARCHITECTURE §Pipeline step 5).

Fronts:
1. Drop a ring of `edge_erode_px` pixels along cloud and coast edges (partly cloudy / mixed
   pixels there read cold and make fake breaks).
2. Gaussian smoothing with σ in km, normalized by the valid weight (masked convolution), so land
   and cloud gaps don't drag values toward zero. Pixels whose kernel is mostly missing
   (`weight < min_weight`) get no gradient.
3. Gradient in °C/km (central differences, x spacing shrinks with cos(lat)).
4. Seam suppression: no gradient where the neighbourhood mixes sensors or observation times
   more than `seam_max_age_jump_h` apart — the composite's patchwork must not look like breaks.
5. Non-maximum suppression across the front + hysteresis threshold (strong pixels above
   `gradient_threshold`, continued by weaker ones above `hysteresis_low_frac` of it), skeleton.
6. Trace the skeleton into polylines; drop connected pieces shorter than `min_length_km`.

Isotherms: marching squares on the same smoothed field every `step_f` °F.

Everything here is plain numpy/scipy/scikit-image on (lat ascending, lon ascending) arrays.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import ndimage

KM_PER_DEG = 111.195  # mean Earth radius 6371 km


@dataclass(frozen=True)
class FrontParams:
    sigma_km: float = 2.0
    threshold: float = 0.15  # °C/km
    low_frac: float = 0.6
    min_length_km: float = 10.0
    seam_max_jump_h: float = 6.0
    edge_erode_px: int = 1
    min_weight: float = 0.5

    @classmethod
    def from_config(cls, raw: dict[str, Any]) -> FrontParams:
        f, c = raw["fronts"], raw["composite"]
        return cls(
            sigma_km=float(f["smoothing_sigma_km"]),
            threshold=float(f["gradient_threshold_c_per_km"]),
            low_frac=float(f.get("hysteresis_low_frac", 0.6)),
            min_length_km=float(f["min_length_km"]),
            seam_max_jump_h=float(c["seam_max_age_jump_h"]),
            edge_erode_px=int(f.get("edge_erode_px", 1)),
            min_weight=float(f.get("min_weight", 0.5)),
        )


@dataclass(frozen=True)
class GeoGrid:
    """Cell centres of a regular lon/lat grid, both ascending, spacing `d` degrees."""

    lon: np.ndarray
    lat: np.ndarray

    @property
    def d(self) -> float:
        return float(np.mean(np.diff(self.lat)))

    @property
    def dy_km(self) -> float:
        return self.d * KM_PER_DEG

    @property
    def dx_km(self) -> np.ndarray:
        """x spacing per row (km)."""
        return float(np.mean(np.diff(self.lon))) * KM_PER_DEG * np.cos(np.deg2rad(self.lat))


@dataclass
class FrontResult:
    smooth: np.ndarray  # smoothed SST (°C), NaN where not usable
    grad: np.ndarray  # |∇T| °C/km after seam suppression, NaN where not computed
    seam: np.ndarray  # True where gradients were suppressed as a composite seam
    mask: np.ndarray  # thinned front pixels
    lines: list[dict[str, Any]]  # GeoJSON features


# --- Field operations ---------------------------------------------------------------------------


def smooth_masked(
    field: np.ndarray, valid: np.ndarray, sigma_px: tuple[float, float]
) -> tuple[np.ndarray, np.ndarray]:
    """Normalized Gaussian smoothing of `field` over `valid` pixels.

    Returns (smoothed, weight); weight is the share of the kernel that fell on valid pixels.
    """
    v = valid & np.isfinite(field)
    num = ndimage.gaussian_filter(np.where(v, field, 0.0), sigma_px, mode="constant", truncate=3.0)
    w = ndimage.gaussian_filter(v.astype(float), sigma_px, mode="constant", truncate=3.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = num / w
    out[w < 1e-6] = np.nan
    return out, w


def gradient_c_per_km(field: np.ndarray, g: GeoGrid) -> tuple[np.ndarray, np.ndarray]:
    """(gx east, gy north) in °C/km by central differences; NaN at edges and next to NaN."""
    gx = np.full(field.shape, np.nan)
    gy = np.full(field.shape, np.nan)
    gx[:, 1:-1] = (field[:, 2:] - field[:, :-2]) / (2 * g.dx_km[:, None])
    gy[1:-1, :] = (field[2:, :] - field[:-2, :]) / (2 * g.dy_km)
    return gx, gy


def seam_mask(
    hours: np.ndarray,
    source: np.ndarray,
    valid: np.ndarray,
    radius_px: int,
    max_jump_h: float,
) -> np.ndarray:
    """True where the (2r+1)² neighbourhood holds valid pixels from different sensors, or whose
    observation times span more than `max_jump_h` hours."""
    size = 2 * radius_px + 1
    big = 1e9
    h = np.where(valid, hours, np.nan)
    hi = ndimage.maximum_filter(np.nan_to_num(h, nan=-big), size=size, mode="nearest")
    lo = ndimage.minimum_filter(np.nan_to_num(h, nan=big), size=size, mode="nearest")
    s = source.astype(np.int16)
    s_hi = ndimage.maximum_filter(np.where(valid, s, -1), size=size, mode="nearest")
    s_lo = ndimage.minimum_filter(np.where(valid, s, 999), size=size, mode="nearest")
    jump = (hi - lo) > max_jump_h
    mixed = (s_hi >= 0) & (s_lo < 999) & (s_hi != s_lo)
    return jump | mixed


def nonmax_suppress(mag: np.ndarray, gx_px: np.ndarray, gy_px: np.ndarray) -> np.ndarray:
    """Keep pixels whose magnitude is ≥ both neighbours along the gradient direction
    (directions binned to 0/45/90/135° in index space; rows = +y)."""
    m = np.nan_to_num(mag, nan=0.0)
    p = np.pad(m, 1)
    h, w = m.shape

    def nb(di: int, dj: int) -> np.ndarray:
        return p[1 + di : 1 + di + h, 1 + dj : 1 + dj + w]

    ang = np.rad2deg(np.arctan2(gy_px, gx_px)) % 180.0
    ang = np.nan_to_num(ang)
    b = np.round(ang / 45.0).astype(int) % 4
    keep = np.zeros(m.shape, bool)
    for k, (di, dj) in enumerate([(0, 1), (1, 1), (1, 0), (1, -1)]):
        sel = b == k
        keep |= sel & (m >= nb(di, dj)) & (m >= nb(-di, -dj))
    return keep & (m > 0)


# --- Tracing a 1-px skeleton into polylines ------------------------------------------------------

_N4 = ((0, 1), (1, 0), (0, -1), (-1, 0))
_DIAG = ((1, 1), (1, -1), (-1, 1), (-1, -1))


def trace_lines(mask: np.ndarray) -> list[np.ndarray]:
    """Split a thin binary mask into pixel paths (arrays of (row, col)) between endpoints and
    junctions; closed loops come back with the first pixel repeated at the end.

    Diagonal steps count only where no 4-neighbour already joins the two pixels, so staircases
    don't turn into fake junctions.
    """
    pts = {(int(i), int(j)) for i, j in np.argwhere(mask)}

    def nbrs(p: tuple[int, int]) -> list[tuple[int, int]]:
        i, j = p
        out = [(i + a, j + b) for a, b in _N4 if (i + a, j + b) in pts]
        for a, b in _DIAG:
            q = (i + a, j + b)
            if q in pts and (i + a, j) not in pts and (i, j + b) not in pts:
                out.append(q)
        return out

    adj = {p: nbrs(p) for p in pts}
    seen: set[tuple[tuple[int, int], tuple[int, int]]] = set()

    def edge(a, b):
        return (a, b) if a <= b else (b, a)

    def walk(a, b) -> list[tuple[int, int]]:
        path = [a, b]
        seen.add(edge(a, b))
        prev, cur = a, b
        while len(adj[cur]) == 2:
            nxt = adj[cur][0] if adj[cur][1] == prev else adj[cur][1]
            if edge(cur, nxt) in seen:
                break
            seen.add(edge(cur, nxt))
            path.append(nxt)
            prev, cur = cur, nxt
        return path

    paths: list[list[tuple[int, int]]] = []
    for start_on_nodes in (True, False):
        for p in sorted(pts):
            if (len(adj[p]) != 2) != start_on_nodes:
                continue
            for q in adj[p]:
                if edge(p, q) not in seen:
                    paths.append(walk(p, q))
    return [np.array(p) for p in paths]


def path_length_km(path: np.ndarray, g: GeoGrid) -> float:
    di = np.diff(path[:, 0]) * g.dy_km
    dx = g.dx_km[path[:-1, 0]]
    dj = np.diff(path[:, 1]) * dx
    return float(np.hypot(di, dj).sum())


def _smooth_coords(xy: np.ndarray) -> np.ndarray:
    """3-point moving average of interior vertices (removes pixel staircase)."""
    if len(xy) < 3:
        return xy
    out = xy.copy()
    out[1:-1] = (xy[:-2] + xy[1:-1] + xy[2:]) / 3.0
    return out


def simplify(xy: np.ndarray, tol: float) -> np.ndarray:
    """Douglas–Peucker simplification of a polyline (same units as `tol`)."""
    if len(xy) < 3:
        return xy
    keep = np.zeros(len(xy), bool)
    keep[[0, -1]] = True
    stack = [(0, len(xy) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        seg = xy[b] - xy[a]
        rel = xy[a + 1 : b] - xy[a]
        n = np.hypot(*seg)
        if n == 0:
            d = np.hypot(rel[:, 0], rel[:, 1])
        else:
            d = np.abs(seg[0] * rel[:, 1] - seg[1] * rel[:, 0]) / n
        k = int(np.argmax(d))
        if d[k] > tol:
            keep[a + 1 + k] = True
            stack += [(a, a + 1 + k), (a + 1 + k, b)]
    return xy[keep]


def _lonlat(path_rc: np.ndarray, g: GeoGrid) -> np.ndarray:
    """Fractional (row, col) → (lon, lat)."""
    lon = g.lon[0] + path_rc[:, 1] * float(np.mean(np.diff(g.lon)))
    lat = g.lat[0] + path_rc[:, 0] * g.d
    return np.column_stack([lon, lat])


def _coords(xy: np.ndarray) -> list[list[float]]:
    return [[round(float(x), 4), round(float(y), 4)] for x, y in xy]


# --- Front detection ----------------------------------------------------------------------------


def smooth_and_gradient(
    sst: np.ndarray, sea: np.ndarray, g: GeoGrid, p: FrontParams
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Steps 1–3 on one field: (smoothed °C, gx, gy in °C/km, valid input mask). NaN wherever
    the gradient can't be trusted (near cloud/coast edges, too little data in the kernel)."""
    valid = np.isfinite(sst) & sea
    if p.edge_erode_px > 0:
        valid = ndimage.binary_erosion(valid, np.ones((3, 3)), iterations=p.edge_erode_px)
    sm, w = smooth_masked(sst, valid, _sigma_px(g, p))
    sm = np.where(valid & (w >= p.min_weight), sm, np.nan)
    gx, gy = gradient_c_per_km(sm, g)
    return sm, gx, gy, valid


def _sigma_px(g: GeoGrid, p: FrontParams) -> tuple[float, float]:
    return (p.sigma_km / g.dy_km, p.sigma_km / float(np.mean(g.dx_km)))


def detect_fronts(
    sst: np.ndarray,
    hours: np.ndarray,
    source: np.ndarray,
    sea: np.ndarray,
    g: GeoGrid,
    p: FrontParams,
) -> FrontResult:
    """Fronts on one field (a single scene, or a composite with seam suppression: no gradient
    where the neighbourhood mixes sensors or times more than `seam_max_jump_h` apart)."""
    sm, gx, gy, valid = smooth_and_gradient(sst, sea, g, p)
    radius = max(1, math.ceil(2.5 * max(_sigma_px(g, p))))
    seam = seam_mask(hours, source, valid, radius, p.seam_max_jump_h)
    gx = np.where(seam, np.nan, gx)
    gy = np.where(seam, np.nan, gy)
    return _fronts_from_gradient(sm, gx, gy, seam & valid, g, p)


def detect_fronts_scenes(
    scenes: list[Any],
    start: np.datetime64,
    end: np.datetime64,
    sea: np.ndarray,
    g: GeoGrid,
    p: FrontParams,
    preference_h: dict[str, float] | None = None,
) -> FrontResult:
    """Fronts from a *gradient composite* (the default for the pipeline).

    Each scene's gradient is computed on that scene alone (one sensor, one time, so no seams),
    then every pixel takes the gradient (and smoothed SST) of the newest scene in which it was
    usable, with the same per-source head start as the SST composite. Thinning and tracing run on
    that field. A seam between scenes can break a line but can't create one.
    """
    pref = preference_h or {}
    start, end = np.datetime64(start, "s"), np.datetime64(end, "s")
    shape = sea.shape
    rank = np.full(shape, -np.inf)
    sm_c = np.full(shape, np.nan)
    gx_c = np.full(shape, np.nan)
    gy_c = np.full(shape, np.nan)
    for s in scenes:
        t = np.datetime64(s.time, "s")
        if not (start < t <= end):
            continue
        sm, gx, gy, _ = smooth_and_gradient(s.sst, sea, g, p)
        r = (t - start) / np.timedelta64(1, "h") + pref.get(s.source, 0.0)
        take = np.isfinite(gx) & np.isfinite(gy) & (r >= rank)
        sm_c[take], gx_c[take], gy_c[take], rank[take] = sm[take], gx[take], gy[take], r
    return _fronts_from_gradient(sm_c, gx_c, gy_c, np.zeros(shape, bool), g, p)


def _fronts_from_gradient(
    sm: np.ndarray, gx: np.ndarray, gy: np.ndarray, seam: np.ndarray, g: GeoGrid, p: FrontParams
) -> FrontResult:
    """Steps 5–6: non-max suppression, hysteresis, skeleton, tracing, length filter."""
    from skimage.filters import apply_hysteresis_threshold
    from skimage.morphology import skeletonize

    mag = np.hypot(gx, gy)
    dx_mean = float(np.mean(g.dx_km))
    keep = nonmax_suppress(mag, gx * dx_mean, gy * g.dy_km)
    nms = np.where(keep, np.nan_to_num(mag), 0.0)
    strong = apply_hysteresis_threshold(nms, p.threshold * p.low_frac, p.threshold)
    thin = skeletonize(strong)

    labels, _ = ndimage.label(thin, structure=np.ones((3, 3)))
    paths = [q for q in trace_lines(thin) if len(q) >= 2]
    comp_len: dict[int, float] = {}
    lengths = []
    for q in paths:
        ln = path_length_km(q, g)
        lengths.append(ln)
        lab = int(labels[q[0, 0], q[0, 1]])
        comp_len[lab] = comp_len.get(lab, 0.0) + ln

    # Temperature step across the break: smoothed SST ± `off` km along the gradient normal.
    off = max(3.0 * p.sigma_km, 4.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        nx, ny = gx / mag, gy / mag

    features: list[dict[str, Any]] = []
    out_mask = np.zeros(thin.shape, bool)
    for q, ln in zip(paths, lengths, strict=True):
        lab = int(labels[q[0, 0], q[0, 1]])
        if comp_len[lab] < p.min_length_km:
            continue
        r, c = q[:, 0], q[:, 1]
        out_mask[r, c] = True
        gm = mag[r, c]
        dj = off * nx[r, c] / g.dx_km[r]
        di = off * ny[r, c] / g.dy_km
        hot = ndimage.map_coordinates(sm, [r + di, c + dj], order=1, cval=np.nan)
        cold = ndimage.map_coordinates(sm, [r - di, c - dj], order=1, cval=np.nan)
        dt = hot - cold
        xy = _lonlat(q.astype(float), g)
        xy = simplify(_smooth_coords(xy), 0.25 * g.d)
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": _coords(xy)},
                "properties": {
                    "id": lab,
                    "length_km": round(ln, 1),
                    "piece_km": round(comp_len[lab], 1),
                    "grad_c_km": _r(np.nanmean(gm), 3),
                    "grad_max_c_km": _r(np.nanmax(gm), 3),
                    "dt_c": _r(np.nanmedian(dt), 2) if np.isfinite(dt).any() else None,
                },
            }
        )
    return FrontResult(smooth=sm, grad=mag, seam=seam, mask=out_mask, lines=features)


def _r(v: float, nd: int) -> float | None:
    return round(float(v), nd) if np.isfinite(v) else None


# --- Isotherms ----------------------------------------------------------------------------------


def isotherms(
    smooth_c: np.ndarray, g: GeoGrid, step_f: float, min_length_km: float = 5.0
) -> list[dict[str, Any]]:
    """Contours of a smoothed SST field every `step_f` °F, one MultiLineString per level.

    Whole-degree levels get `major: true` (drawn heavier, labelled).
    """
    from skimage.measure import find_contours

    tf = smooth_c * 1.8 + 32.0
    ok = np.isfinite(tf)
    if not ok.any():
        return []
    lo = math.ceil(np.nanmin(tf) / step_f) * step_f
    hi = np.nanmax(tf)
    levels = np.round(np.arange(lo, hi + 1e-9, step_f), 3)
    features = []
    for lev in levels:
        lines = []
        for c in find_contours(tf, float(lev), mask=ok):
            rc = np.asarray(c)
            if len(rc) < 2:
                continue
            ri = np.clip(np.round(rc[:, 0]).astype(int), 0, len(g.lat) - 1)
            dy = np.diff(rc[:, 0]) * g.dy_km
            dx = np.diff(rc[:, 1]) * g.dx_km[ri[:-1]]
            if np.hypot(dy, dx).sum() < min_length_km:
                continue
            xy = simplify(_lonlat(rc, g), 0.25 * g.d)
            lines.append(_coords(xy))
        if lines:
            features.append(
                {
                    "type": "Feature",
                    "geometry": {"type": "MultiLineString", "coordinates": lines},
                    "properties": {
                        "temp_f": float(lev),
                        "temp_c": round((float(lev) - 32.0) / 1.8, 3),
                        "major": bool(abs(lev - round(lev)) < 1e-6),
                    },
                }
            )
    return features


def feature_collection(features: list[dict[str, Any]], props: dict[str, Any]) -> dict[str, Any]:
    return {"type": "FeatureCollection", "properties": props, "features": features}
