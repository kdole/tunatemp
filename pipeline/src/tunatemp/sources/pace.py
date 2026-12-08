"""PACE OCI Level-2 NRT chlorophyll swaths (OB.DAAC via earthaccess; ADR-033).

Each granule is a 5-minute swath file (`PACE_OCI.<start>.L2.OC_BGC.V3_2.NRT.nc`, 7–19 MB over
our region) with groups `geophysical_data` (`chlor_a` mg m-3, `l2_flags`) and `navigation_data`
(2-D `longitude`/`latitude`). Granules reach the catalogue ~3 h after the overpass
(data-sources.md).

Every granule read is kept in the store, already on the display grid
(`cache/chlpass/v1/<tag>/<YYYYMMDDTHHMMSS>.npz`, keyed by the catalogue start time; empty marker
when it has no good pixel), so the hourly run downloads a granule once. `<tag>` hashes the
display grid, the flag list, the gridding reach and `PASS_VERSION`. Values are int16 thousandths
of log10(mg m-3), as the published chlorophyll grids (`valuegrid.CHL`). A cache problem never
fails a run.
"""

from __future__ import annotations

import hashlib
import io
import tempfile
import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np
import xarray as xr

from tunatemp.cache import id_time
from tunatemp.chlpass import l2_bad, pixel_spacing_km, swath_to_grid
from tunatemp.config import Config
from tunatemp.grid import DisplayGrid
from tunatemp.publish import Store
from tunatemp.util import describe_error, log

SHORT_NAME = "PACE_OCI_L2_BGC_NRT"
PREFIX = "cache/chlpass/v1"
SCALE = 1000.0  # log10(mg m-3) = int16 / SCALE
FILL = np.iinfo(np.int16).min
# Bump when what a cached granule holds changes (reader, mask handling, gridding, encoding).
PASS_VERSION = 2  # 2: also caches `viewed`
GRANULE_MINUTES = 5
# A pixel the sensor viewed usefully, cloud or not: these flags mean the view itself was unusable
# (too oblique at the swath edge, sun too low), so the pass didn't really look there.
GEOMETRY_FLAGS = ("HISATZEN", "HISOLZEN", "NAVFAIL")


@dataclass(frozen=True)
class Granule:
    time: np.datetime64  # catalogue start time (UTC, naive): cache key and pass grouping
    log_chl: np.ndarray | None  # display grid, NaN = not observed; None = no good pixel
    # Display cells the granule viewed with usable geometry (clear or cloudy); None = none. Tells
    # "clouded over" from "the orbit only clipped the region at its swath edge" (2026-12-07 19:38Z).
    viewed: np.ndarray | None = None


def granule_time(g) -> np.datetime64:
    begin = g["umm"]["TemporalExtent"]["RangeDateTime"]["BeginningDateTime"]
    return np.datetime64(begin.replace("Z", "")[:19], "s")


def read_granule(
    path: str, grid: DisplayGrid, use_flags: Sequence[str], max_frac: float, pad_deg: float = 0.1
) -> tuple[np.ndarray, np.ndarray]:
    """(log10 chlor_a on the display grid (north first), NaN where not observed or flagged;
    bool grid of cells viewed with usable geometry, see `GEOMETRY_FLAGS`)."""
    b = grid.bbox
    with xr.open_dataset(path, group="navigation_data") as nav:
        lon = nav.longitude.values.astype(float)
        lat = nav.latitude.values.astype(float)
    with xr.open_dataset(path, group="geophysical_data") as geo:
        chl = geo.chlor_a.values.astype(float)
        fl = geo.l2_flags
        meanings, masks = fl.attrs["flag_meanings"], fl.attrs["flag_masks"]
        bad = l2_bad(fl.values, meanings, masks, use_flags)
        oblique = l2_bad(fl.values, meanings, masks, GEOMETRY_FLAGS)
    near = (
        (lon >= b.lon_min - pad_deg)
        & (lon <= b.lon_max + pad_deg)
        & (lat >= b.lat_min - pad_deg)
        & (lat <= b.lat_max + pad_deg)
    )
    if not near.any():
        return np.full(grid.shape, np.nan), np.zeros(grid.shape, bool)
    # Cut to the rows/columns that touch the bbox (keeps the swath's 2-D layout for spacing).
    rows, cols = np.where(near)
    sl = np.s_[rows.min() : rows.max() + 1, cols.min() : cols.max() + 1]
    lon, lat, chl, bad, oblique = lon[sl], lat[sl], chl[sl], bad[sl], oblique[sl]
    spacing = pixel_spacing_km(lon, lat)
    with np.errstate(invalid="ignore", divide="ignore"):
        logc = np.where(~bad & (chl > 0), np.log10(chl), np.nan)
    grid_chl = swath_to_grid(lon, lat, logc, spacing, grid.lon, grid.lat, max_frac)
    looked = np.where(oblique, np.nan, 1.0)
    viewed = np.isfinite(swath_to_grid(lon, lat, looked, spacing, grid.lon, grid.lat, max_frac))
    return grid_chl, viewed


def _tag(grid: DisplayGrid, use_flags: Sequence[str], max_frac: float) -> str:
    h = hashlib.sha1(f"chlpass-v{PASS_VERSION}".encode())
    h.update(np.asarray(grid.lon, np.float64).tobytes())
    h.update(np.asarray(grid.lat, np.float64).tobytes())
    h.update(",".join(sorted(use_flags)).encode())
    h.update(f"{max_frac:.4f}".encode())
    return h.hexdigest()[:10]


def encode(t: np.datetime64, log_chl: np.ndarray | None, viewed: np.ndarray | None = None) -> bytes:
    if log_chl is None or not np.isfinite(log_chl).any():
        q = np.zeros((0, 0), np.int16)
    else:
        lim = np.iinfo(np.int16).max
        q = np.where(np.isfinite(log_chl), np.round(log_chl * SCALE).clip(-lim, lim), FILL).astype(
            np.int16
        )
    if viewed is None or not viewed.any():
        vb, vshape = np.zeros(0, np.uint8), np.zeros(2, np.int64)
    else:
        vb, vshape = np.packbits(viewed.ravel()), np.array(viewed.shape, np.int64)
    buf = io.BytesIO()
    np.savez_compressed(
        buf, chl=q, viewed=vb, viewed_shape=vshape, time=np.array(str(np.datetime64(t, "s")))
    )
    return buf.getvalue()


def decode(data: bytes) -> tuple[np.datetime64, np.ndarray | None, np.ndarray | None]:
    """(time, log10 chl or None, viewed or None)."""
    with np.load(io.BytesIO(data)) as z:
        t = np.datetime64(str(z["time"]), "s")
        q = z["chl"]
        vb, vshape = z["viewed"], tuple(int(x) for x in z["viewed_shape"])
    chl = None if q.size == 0 else np.where(q == FILL, np.nan, q / SCALE)
    viewed = None
    if vb.size:
        viewed = np.unpackbits(vb, count=vshape[0] * vshape[1]).astype(bool).reshape(vshape)
    return t, chl, viewed


def _sid(t: np.datetime64) -> str:
    return str(np.datetime64(t, "s")).replace("-", "").replace(":", "")


class PassCache:
    """`store` None = no cache."""

    def __init__(
        self, store: Store | None, grid: DisplayGrid, use_flags: Sequence[str], max_frac: float
    ):
        self.store = store
        self.shape = grid.shape
        self.root = f"{PREFIX}/{_tag(grid, use_flags, max_frac)}"
        self.stored = 0
        self._ids: set[str] | None = None

    def ids(self) -> set[str]:
        if self.store is None:
            return set()
        if self._ids is None:
            try:
                keys = self.store.list(f"{self.root}/")
                self._ids = {k.rsplit("/", 1)[1].removesuffix(".npz") for k in keys}
            except Exception as e:  # noqa: BLE001
                log(f"chl pass: cache listing failed ({describe_error(e, 300)})", "warning")
                self._ids = set()
        return self._ids

    def get(self, t: np.datetime64) -> Granule | None:
        """The cached granule, or None if it isn't cached (or is unreadable)."""
        sid = _sid(t)
        if self.store is None or sid not in self.ids():
            return None
        try:
            data = self.store.get(f"{self.root}/{sid}.npz")
            if data is None:
                return None
            _, v, viewed = decode(data)
        except Exception as e:  # noqa: BLE001
            log(f"chl pass: cached {sid} unreadable ({describe_error(e, 200)})", "warning")
            return None
        if any(a is not None and a.shape != self.shape for a in (v, viewed)):
            return None
        return Granule(t, v, viewed)

    def put(self, g: Granule) -> None:
        if self.store is None:
            return
        sid = _sid(g.time)
        try:
            self.store.put(
                f"{self.root}/{sid}.npz",
                encode(g.time, g.log_chl, g.viewed),
                "application/octet-stream",
                "no-store",
            )
            self.ids().add(sid)
            self.stored += 1
        except Exception as e:  # noqa: BLE001
            log(f"chl pass: caching {sid} failed ({describe_error(e, 200)})", "warning")

    def prune(self, before: np.datetime64) -> int:
        """Delete cached granules (all tags) that started before `before`."""
        if self.store is None:
            return 0
        try:
            old = []
            for k in self.store.list(f"{PREFIX}/"):
                stem = k.rsplit("/", 1)[1].removesuffix(".npz")
                try:
                    t = id_time(stem)
                except ValueError:
                    continue
                if t < before:
                    old.append(k)
            if old:
                self.store.delete(old)
            return len(old)
        except Exception as e:  # noqa: BLE001
            log(f"chl pass: cache pruning failed ({describe_error(e, 300)})", "warning")
            return 0


def search(cfg: Config, start: datetime, end: datetime) -> list:
    """Catalogue entries for granules over the bbox starting in (start, end]."""
    import earthaccess

    b = cfg.bbox
    res = earthaccess.search_data(
        short_name=SHORT_NAME,
        bounding_box=(b.lon_min, b.lat_min, b.lon_max, b.lat_max),
        temporal=(start - timedelta(minutes=GRANULE_MINUTES), end),
    )
    t0, t1 = (np.datetime64(t.replace(tzinfo=None), "s") for t in (start, end))
    return [r for r in res if t0 < granule_time(r) <= t1]


def download(
    entries: list, grid: DisplayGrid, use_flags: Sequence[str], max_frac: float
) -> tuple[list[Granule], list[str]]:
    """Download and grid `entries` → (granules read, errors). Raises only if every one failed."""
    import earthaccess

    if not entries:
        return [], []
    out: list[Granule] = []
    errors: list[str] = []
    with tempfile.TemporaryDirectory() as tmp, warnings.catch_warnings():
        warnings.simplefilter("ignore")
        got = earthaccess.download(
            entries, tmp, show_progress=False, pqdm_kwargs={"exception_behaviour": "ignore"}
        )
        for r, item in zip(entries, got, strict=True):
            t = granule_time(r)
            if isinstance(item, BaseException):
                errors.append(f"{_sid(t)}: {describe_error(item, 200)}")
                continue
            try:
                v, viewed = read_granule(str(item), grid, use_flags, max_frac)
            except Exception as e:  # noqa: BLE001 — one bad file mustn't lose the others
                errors.append(f"{_sid(t)}: {describe_error(e, 200)}")
                continue
            out.append(
                Granule(t, v if np.isfinite(v).any() else None, viewed if viewed.any() else None)
            )
    if errors and not out:
        raise RuntimeError(f"all {len(entries)} PACE downloads failed ({errors[0]})")
    return out, errors
