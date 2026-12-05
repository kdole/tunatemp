"""Scene cache: every SST scene the pipeline has read (one GOES-18 hour, one VIIRS granule), kept
in the store already cut to the bbox and on the analysis grid (ADR-024).

Each run loads the cached scenes for its window and downloads only what isn't cached, so a source
that is down (CoastWatch blacklisting runner IPs, 2026-12-04) costs only the hours since the last
good run, and a re-run of an hour can't come out worse than the first try. Scenes with no clear
pixel are cached as empty markers so cloudy granules aren't downloaded again either.

Keys: `cache/scenes/v1/<tag>/<source>/<YYYYMMDDTHHMMSS>.npz`, where `<tag>` hashes the analysis
grid, the quality threshold and `SCENE_VERSION` (so a config change or a reader change starts a
fresh cache; the old one ages out through `prune`) and the time is the scene's observation time.
Values are int16 thousandths of °C around 15 °C (−17.7 … 47.7 °C; the same encoding as the
published SST grids, so a cached run publishes the same values), zlib-compressed.

A cache problem never fails a run: it's logged and the run downloads as if the cache were empty.
"""

from __future__ import annotations

import hashlib
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import numpy as np

from tunatemp.composite import Scene
from tunatemp.grid import LonLatGrid
from tunatemp.publish import Store
from tunatemp.util import describe_error, log

PREFIX = "cache/scenes/v1"
SCALE, OFFSET = 1000.0, 15.0  # °C = int16 / SCALE + OFFSET, as valuegrid.SST_C
FILL = np.iinfo(np.int16).min
CACHE_CONTROL = "no-store"
# Bump whenever what a cached scene holds changes: the readers (`goes.hours_from_subset`,
# `viirs.read_granule`: bias correction, quality filter, units), `grid.to_lonlat_grid` or the
# encoding below. tests/test_cache.py pins a checksum of their output to this number, so such a
# change fails that test until both are updated.
SCENE_VERSION = 1


def scene_id(t: np.datetime64 | datetime) -> str:
    """Observation time → key stem, e.g. 20261204T170000."""
    t64 = np.datetime64(t.replace(tzinfo=None) if isinstance(t, datetime) else t, "s")
    return str(t64).replace("-", "").replace(":", "")


def id_time(sid: str) -> np.datetime64:
    s = sid
    return np.datetime64(f"{s[0:4]}-{s[4:6]}-{s[6:8]}T{s[9:11]}:{s[11:13]}:{s[13:15]}", "s")


def grid_tag(g: LonLatGrid, q_min: int) -> str:
    h = hashlib.sha1(f"scene-v{SCENE_VERSION}".encode())
    h.update(np.asarray(g.lon, np.float64).tobytes())
    h.update(np.asarray(g.lat, np.float64).tobytes())
    h.update(str(q_min).encode())
    return h.hexdigest()[:10]


def quantize(sst: np.ndarray | None) -> np.ndarray:
    """SST °C → the stored int16 (an empty array for no clear pixel)."""
    if sst is None or not np.isfinite(sst).any():
        return np.zeros((0, 0), np.int16)
    lim = np.iinfo(np.int16).max
    q = np.round((sst - OFFSET) * SCALE).clip(-lim, lim)
    return np.where(np.isfinite(sst), q, FILL).astype(np.int16)


def encode(t: np.datetime64, sst: np.ndarray | None) -> bytes:
    """`sst` None (or no finite pixel) → an empty marker."""
    q = quantize(sst)
    buf = io.BytesIO()
    np.savez_compressed(buf, sst=q, time=np.array(str(np.datetime64(t, "s"))))
    return buf.getvalue()


def decode(data: bytes) -> tuple[np.datetime64, np.ndarray | None]:
    with np.load(io.BytesIO(data)) as z:
        t = np.datetime64(str(z["time"]), "s")
        q = z["sst"]
    if q.size == 0:
        return t, None
    return t, np.where(q == FILL, np.nan, q / SCALE + OFFSET)


class SceneCache:
    """`store` None = no cache (every scene is downloaded)."""

    def __init__(self, store: Store | None, g: LonLatGrid, q_min: int, workers: int = 8):
        self.store = store
        self.shape = g.shape
        self.root = f"{PREFIX}/{grid_tag(g, q_min)}"
        self.workers = workers
        self._ids: dict[str, set[str]] = {}
        self.stored = 0

    def _key(self, source: str, sid: str) -> str:
        return f"{self.root}/{source}/{sid}.npz"

    def ids(self, source: str) -> set[str]:
        """Scene ids cached for `source` (empty markers included)."""
        if self.store is None:
            return set()
        if source not in self._ids:
            try:
                keys = self.store.list(f"{self.root}/{source}/")
                self._ids[source] = {k.rsplit("/", 1)[1].removesuffix(".npz") for k in keys}
            except Exception as e:  # noqa: BLE001
                log(f"cache: listing {source} failed ({describe_error(e, 300)})", "warning")
                self._ids[source] = set()
        return self._ids[source]

    def load(self, source: str, t0: np.datetime64, t1: np.datetime64) -> list[Scene]:
        """Cached scenes with clear pixels and `t0 < time <= t1`."""
        want = [s for s in sorted(self.ids(source)) if t0 < id_time(s) <= t1]
        if not want:
            return []

        def get(sid: str) -> Scene | None:
            try:
                data = self.store.get(self._key(source, sid))  # type: ignore[union-attr]
                if data is None:
                    return None
                t, sst = decode(data)
            except Exception as e:  # noqa: BLE001
                log(f"cache: {source}/{sid} unreadable ({describe_error(e, 200)})", "warning")
                self.ids(source).discard(sid)  # so it's downloaded again
                return None
            if sst is None:
                return None
            if sst.shape != self.shape:
                self.ids(source).discard(sid)
                return None
            return Scene(source, t, sst)

        with ThreadPoolExecutor(self.workers) as pool:
            return [s for s in pool.map(get, want) if s is not None]

    def put(
        self,
        source: str,
        t: np.datetime64,
        sst: np.ndarray | None,
        key_t: np.datetime64 | None = None,
    ) -> None:
        """Cache a scene observed at `t` (None = no clear pixel) under `key_t` (default `t`): the
        time known before downloading (VIIRS: the catalogue's granule start, which can differ
        from the time in the file)."""
        if self.store is None:
            return
        sid = scene_id(t if key_t is None else key_t)
        try:
            self.store.put(
                self._key(source, sid), encode(t, sst), "application/octet-stream", CACHE_CONTROL
            )
            self.ids(source).add(sid)
            self.stored += 1
        except Exception as e:  # noqa: BLE001
            log(f"cache: storing {source}/{sid} failed ({describe_error(e, 200)})", "warning")

    def prune(self, before: np.datetime64) -> int:
        """Delete cached scenes observed before `before` (all sources and grids)."""
        if self.store is None:
            return 0
        try:
            old = []
            for k in self.store.list(f"{PREFIX}/"):
                stem = k.rsplit("/", 1)[1].removesuffix(".npz")
                try:
                    if id_time(stem) < before:
                        old.append(k)
                except ValueError:
                    continue
            if old:
                self.store.delete(old)
            return len(old)
        except Exception as e:  # noqa: BLE001
            log(f"cache: pruning failed ({describe_error(e, 300)})", "warning")
            return 0
