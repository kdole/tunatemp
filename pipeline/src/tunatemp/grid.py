"""The pipeline's two grids (ARCHITECTURE §Regrid, ADR-010) and regridding onto them.

- Analysis grid: lon/lat cell centres at the ACSPO native 0.02° (centres on odd hundredths,
  matching `goes_west` and the VIIRS L3U files). Compositing and fronts run here.
- Display grid: the same bbox, `display_deg` columns, and rows evenly spaced in Web Mercator y,
  stored north → south. Drawn as a MapLibre image with its corners on the bbox, it lines up with
  the base map exactly.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import xarray as xr

from tunatemp.config import BBox, Config

EARTH_RADIUS_M = 6378137.0  # Web Mercator sphere


def merc_y(lat_deg):
    """Web Mercator y (metres) of a latitude."""
    return EARTH_RADIUS_M * np.log(np.tan(np.pi / 4 + np.deg2rad(lat_deg) / 2))


def inv_merc_y(y):
    """Latitude (degrees) of a Web Mercator y (metres)."""
    return np.rad2deg(2 * np.arctan(np.exp(np.asarray(y) / EARTH_RADIUS_M)) - np.pi / 2)


@dataclass(frozen=True)
class LonLatGrid:
    """Regular lon/lat cell centres, latitude ascending."""

    lon: np.ndarray
    lat: np.ndarray

    @property
    def shape(self) -> tuple[int, int]:
        return len(self.lat), len(self.lon)


def _centres(lo: float, hi: float, d: float) -> np.ndarray:
    """Centres (k + ½)·d of the cells whose centre lies in [lo, hi]."""
    eps = 1e-6
    k0 = math.ceil(lo / d - 0.5 - eps)
    k1 = math.floor(hi / d - 0.5 + eps)
    return np.round((np.arange(k0, k1 + 1) + 0.5) * d, 6)


def analysis_grid(cfg: Config) -> LonLatGrid:
    d = float(cfg["grid"]["analysis_deg"])
    b = cfg.bbox
    return LonLatGrid(lon=_centres(b.lon_min, b.lon_max, d), lat=_centres(b.lat_min, b.lat_max, d))


@dataclass(frozen=True)
class DisplayGrid:
    """`width` columns linear in lon, `height` rows linear in Web Mercator y, row 0 = north."""

    bbox: BBox
    width: int
    height: int

    @property
    def shape(self) -> tuple[int, int]:
        return self.height, self.width

    @property
    def lon(self) -> np.ndarray:
        b = self.bbox
        return b.lon_min + (np.arange(self.width) + 0.5) * (b.lon_max - b.lon_min) / self.width

    @property
    def row_edges_y(self) -> np.ndarray:
        """Mercator y of the row edges, north → south (height + 1 values)."""
        return np.linspace(merc_y(self.bbox.lat_max), merc_y(self.bbox.lat_min), self.height + 1)

    @property
    def lat(self) -> np.ndarray:
        """Latitude of each row centre, north → south."""
        e = self.row_edges_y
        return inv_merc_y((e[:-1] + e[1:]) / 2)


def display_grid(cfg: Config) -> DisplayGrid:
    d = float(cfg["grid"]["display_deg"])
    b = cfg.bbox
    return DisplayGrid(
        bbox=b,
        width=round((b.lon_max - b.lon_min) / d),
        height=round((b.lat_max - b.lat_min) / d),
    )


def _dim(da: xr.DataArray, prefix: str) -> str:
    return next(n for n in da.dims if str(n).startswith(prefix))


def _spacing(coord: np.ndarray) -> float:
    return float(np.abs(np.diff(coord)).mean()) if len(coord) > 1 else 1.0


def regrid(
    da: xr.DataArray, lon: np.ndarray, lat: np.ndarray, method: str = "nearest"
) -> np.ndarray:
    """Sample a 2-D lat/lon field at the given centres → array (len(lat), len(lon)).

    `nearest` (SST passes, flags) takes the nearest source cell within one cell spacing, so it
    never smears data past the source's edge. `linear` (coarse fields like 4 km chlorophyll)
    interpolates bilinearly and falls back to nearest where a neighbour is missing, so the
    coastal strip isn't lost.
    """
    la, lo = _dim(da, "lat"), _dim(da, "lon")
    da = da.transpose(la, lo).sortby(la).sortby(lo)
    tol = 0.51 * max(_spacing(da[la].values), _spacing(da[lo].values))
    tgt = {la: xr.DataArray(lat, dims="y"), lo: xr.DataArray(lon, dims="x")}

    def near() -> np.ndarray:
        # Orthogonal nearest selection, then blank cells farther than `tol` from any source cell.
        sel = da.sel({la: lat, lo: lon}, method="nearest").values.astype(float)
        far_y = np.abs(da[la].sel({la: lat}, method="nearest").values - lat) > tol
        far_x = np.abs(da[lo].sel({lo: lon}, method="nearest").values - lon) > tol
        sel[far_y, :] = np.nan
        sel[:, far_x] = np.nan
        return sel

    if method == "nearest":
        return near()
    if method == "linear":
        lin = da.interp(tgt, method="linear").values.astype(float)
        return np.where(np.isnan(lin), near(), lin)
    raise ValueError(f"unknown method {method!r}")


def to_lonlat_grid(da: xr.DataArray, g: LonLatGrid) -> np.ndarray:
    """Put a field already on the same cell centres (e.g. ACSPO 0.02° → analysis grid) onto `g`:
    nearest match within a quarter cell, NaN where the source has no cell. Leading dimensions
    (time) are kept; the result's last two axes are (lat ascending, lon ascending)."""
    la, lo = _dim(da, "lat"), _dim(da, "lon")
    d = min(_spacing(g.lat), _spacing(g.lon))
    da = da.sortby(la).sortby(lo)
    out = da.reindex({la: g.lat, lo: g.lon}, method="nearest", tolerance=0.25 * d)
    dims = [x for x in out.dims if x not in (la, lo)] + [la, lo]
    return out.transpose(*dims).values.astype(float)


# --- Land / open-sea mask ------------------------------------------------------------------------

MUR_DATASET = "jplMURSST41"
MUR_MASK_TIME = "2025-08-01T09:00:00Z"  # the mask is static; any day works


def cache_dir() -> Path:
    import os

    d = Path(os.environ.get("TUNATEMP_CACHE", Path(__file__).resolve().parents[2] / "cache"))
    d.mkdir(parents=True, exist_ok=True)
    return d


STATIC_DIR = Path(__file__).resolve().parents[2] / "static"


def mask_from_npz(path: Path) -> xr.DataArray:
    with np.load(path) as z:
        return xr.DataArray(
            z["mask"],
            dims=("latitude", "longitude"),
            coords={"latitude": z["latitude"], "longitude": z["longitude"]},
            name="mask",
        )


def mur_mask(cfg: Config) -> xr.DataArray:
    """MUR's 0.01° land/sea mask over the bbox (1 = open sea).

    The mask is static, so the configured region's copy is committed in `pipeline/static/`
    (`save_static_mask`); runs never depend on ERDDAP for it (ADR-019). A new bbox falls back to
    downloading it once into the cache.
    """
    from tunatemp.sources import erddap

    b = cfg.bbox
    stem = f"mur_mask_{b.lon_min}_{b.lat_min}_{b.lon_max}_{b.lat_max}"
    static = STATIC_DIR / f"{stem}.npz"
    if static.exists():
        return mask_from_npz(static)
    path = cache_dir() / f"{stem}.nc"
    if not path.exists():
        ds = erddap.from_servers(
            erddap.PFEG,
            MUR_DATASET,
            lambda info: erddap.fetch_subset(info, ["mask"], b, time=MUR_MASK_TIME),
        )
        ds.mask.squeeze(drop=True).to_netcdf(path)
    with xr.open_dataarray(path) as m:
        return m.load()


def save_static_mask(cfg: Config) -> Path:
    """Write the region's MUR mask to `pipeline/static/` (run once per new bbox, then commit)."""
    b = cfg.bbox
    m = mur_mask(cfg)
    STATIC_DIR.mkdir(exist_ok=True)
    out = STATIC_DIR / f"mur_mask_{b.lon_min}_{b.lat_min}_{b.lon_max}_{b.lat_max}.npz"
    np.savez_compressed(
        out,
        mask=m.values.astype(np.int8),
        latitude=m["latitude"].values,
        longitude=m["longitude"].values,
    )
    return out


def open_sea_mask(cfg: Config, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """True for open-ocean cells: MUR mask == 1, minus config `exclude_water` (SF Bay etc.)."""
    from tunatemp.geo import excluded_water

    sea = regrid(mur_mask(cfg), lon, lat, "nearest") == 1
    return sea & ~excluded_water(lon, lat, cfg)


def coast_fill_cells(cfg: Config, lon: np.ndarray, lat: np.ndarray, sea_band: float) -> np.ndarray:
    """Cells the display may fill from nearby clear sea (ADR-027): MUR land or lake, and open-sea
    cells within `sea_band` cells of it (the sources drop the first coastal pixel in ~30 % of
    places). Never config `exclude_water` (water the map shows, e.g. SF Bay, stays empty)."""
    from scipy.ndimage import distance_transform_edt

    from tunatemp.geo import excluded_water

    mur_sea = regrid(mur_mask(cfg), lon, lat, "nearest") == 1
    coastal = mur_sea & (distance_transform_edt(mur_sea) <= sea_band)
    return (~mur_sea | coastal) & ~excluded_water(lon, lat, cfg)


def extend_to_coast(
    values: np.ndarray, sea: np.ndarray, fill: np.ndarray, max_cells: float
) -> np.ndarray:
    """Copy the nearest clear open-sea value into empty `fill` cells up to `max_cells` away.

    Display only. MUR's ~1 km mask and the base map's OSM coastline disagree by a cell or two,
    and the sources often drop the coastal pixel, which left gaps along the shore. The app draws
    OSM land over the data, so values pushed onto land are hidden and the coast is clipped
    cleanly (ADR-027). Offshore cloud stays empty: only `fill` cells near a clear one change.
    """
    from scipy.ndimage import distance_transform_edt

    src = sea & np.isfinite(values)
    if max_cells <= 0 or not src.any():
        return values
    dist, (iy, ix) = distance_transform_edt(~src, return_indices=True)
    todo = fill & ~np.isfinite(values) & (dist <= max_cells)
    out = values.copy()
    out[todo] = values[iy[todo], ix[todo]]
    return out
