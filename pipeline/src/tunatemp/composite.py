"""Per-pixel "most recent clear" SST composite on the analysis grid (PLAN Phase 3, ARCHITECTURE
§Pipeline step 4).

Input is a list of scenes (one GOES-18 hour, or one VIIRS granule), each already quality-filtered,
bias-corrected and on the analysis grid. For every pixel the composite keeps the newest clear
value in the window and records when it was seen and by which sensor, so the app can show age and
front detection can find seams (neighbours seen at different times or by different sensors).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

import numpy as np

# Source codes stored in the `sst_<w>h_source` grid (0 = no data). Never renumber: published
# grids keep these codes.
SOURCES: dict[int, str] = {1: "goes18", 2: "n20", 3: "n21"}
SOURCE_CODE: dict[str, int] = {v: k for k, v in SOURCES.items()}
NO_SOURCE = 0


@dataclass(frozen=True)
class Scene:
    source: str  # key of SOURCE_CODE
    time: np.datetime64  # observation time (UTC, naive)
    sst: np.ndarray  # (lat, lon) on the analysis grid, °C, NaN where not clear

    def __post_init__(self) -> None:
        if self.source not in SOURCE_CODE:
            raise ValueError(f"unknown source {self.source!r}")


@dataclass(frozen=True)
class Composite:
    sst: np.ndarray  # °C, NaN where never clear in the window
    time: np.ndarray  # datetime64[s], NaT where never clear
    source: np.ndarray  # int8 codes from SOURCES, NO_SOURCE where never clear
    scenes: dict[str, int]  # scenes used per source
    newest: dict[str, np.datetime64]  # newest scene time per source

    def age_h(self, at: np.datetime64) -> np.ndarray:
        """Hours between each pixel's observation and `at` (NaN where never clear)."""
        return (np.datetime64(at, "s") - self.time) / np.timedelta64(1, "h")

    def hours_since(self, t0: np.datetime64) -> np.ndarray:
        """Observation time as float hours after `t0` (NaN where never clear) — for seam tests."""
        return (self.time - np.datetime64(t0, "s")) / np.timedelta64(1, "h")


def composite(
    scenes: Iterable[Scene],
    start: np.datetime64,
    end: np.datetime64,
    preference_h: Mapping[str, float] | None = None,
) -> Composite:
    """Newest clear value per pixel among scenes with `start < time <= end`.

    `preference_h` gives a source a head start: a VIIRS pass with preference 2 beats any GOES
    scene less than 2 h newer (VIIRS is sharper and its cloud mask is better). Ties go to the
    later scene in input order.
    """
    pref = dict(preference_h or {})
    start, end = np.datetime64(start, "s"), np.datetime64(end, "s")
    inside = [s for s in scenes if start < np.datetime64(s.time, "s") <= end]
    if not inside:
        raise ValueError("no scenes in the window")
    shape = inside[0].sst.shape
    rank = np.full(shape, -np.inf)  # effective time (hours after `start`) of the kept value
    sst = np.full(shape, np.nan)
    time = np.full(shape, np.datetime64("NaT", "s"), dtype="datetime64[s]")
    source = np.full(shape, NO_SOURCE, dtype=np.int8)
    counts: dict[str, int] = {}
    newest: dict[str, np.datetime64] = {}
    for s in inside:
        if s.sst.shape != shape:
            raise ValueError(f"scene shape {s.sst.shape} != {shape}")
        t = np.datetime64(s.time, "s")
        r = (t - start) / np.timedelta64(1, "h") + pref.get(s.source, 0.0)
        take = np.isfinite(s.sst) & (r >= rank)
        sst[take] = s.sst[take]
        time[take] = t
        source[take] = SOURCE_CODE[s.source]
        rank[take] = r
        counts[s.source] = counts.get(s.source, 0) + 1
        newest[s.source] = max(newest.get(s.source, t), t)
    return Composite(sst=sst, time=time, source=source, scenes=counts, newest=newest)
