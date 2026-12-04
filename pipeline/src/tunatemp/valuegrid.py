"""Value grids (ADR-007, ADR-010): a scalar layer on the display grid as scaled int16.

Two files per layer:
- `<layer>.grid.bin`  — little-endian int16, row-major, row 0 = north, gzip-compressed
  (uploaded with `Content-Encoding: gzip`, so browsers inflate it transparently).
- `<layer>.grid.json` — the header below.

Decoding: raw == nodata → no data; else v = raw * scale + offset; if transform == "log10",
value = 10 ** v. Columns are linear in longitude and rows linear in Web Mercator y between the
bbox edges (`rows: "web-mercator"`), so the grid is drawn as an image with corners on the bbox.
"""

from __future__ import annotations

import gzip
from dataclasses import dataclass
from typing import Any

import numpy as np

from tunatemp.grid import DisplayGrid

FORMAT = "tunatemp-valuegrid"
VERSION = 1
NODATA = -32768
RAW_MIN, RAW_MAX = -32767, 32767


@dataclass(frozen=True)
class Encoding:
    scale: float
    offset: float
    units: str
    transform: str | None = None  # "log10" for chlorophyll

    def to_raw(self, values: np.ndarray) -> np.ndarray:
        v = np.asarray(values, dtype=float)
        with np.errstate(divide="ignore", invalid="ignore"):
            if self.transform == "log10":
                v = np.where(v > 0, np.log10(v), np.nan)
            raw = np.round((v - self.offset) / self.scale)
        out = np.clip(np.nan_to_num(raw, nan=0.0), RAW_MIN, RAW_MAX).astype("<i2")
        out[~np.isfinite(raw)] = NODATA
        return out

    def from_raw(self, raw: np.ndarray) -> np.ndarray:
        v = raw.astype(float) * self.scale + self.offset
        if self.transform == "log10":
            v = 10.0**v
        v[raw == NODATA] = np.nan
        return v


# Ranges: SST −17.8…47.8 °C at 0.001 °C (coarse: 0.01 °C); age 0…327 h at 0.01 h;
# chl 10^±32 mg/m³ at 0.23 %.
SST_C = Encoding(scale=0.001, offset=15.0, units="degC")
SST_C_COARSE = Encoding(scale=0.01, offset=15.0, units="degC")  # smooth backgrounds (MUR)
AGE_H = Encoding(scale=0.01, offset=0.0, units="h")
CHL = Encoding(scale=0.001, offset=0.0, units="mg m-3", transform="log10")
FLAG = Encoding(scale=1.0, offset=0.0, units="1")
SSH_M = Encoding(scale=0.001, offset=0.0, units="m")  # sea-level anomaly, 1 mm


def encode(
    values: np.ndarray, enc: Encoding, grid: DisplayGrid, meta: dict[str, Any] | None = None
) -> tuple[bytes, dict[str, Any]]:
    """Return (gzip-compressed .bin bytes, header). `values` is (height, width), north first."""
    if values.shape != grid.shape:
        raise ValueError(f"values shape {values.shape} != display grid {grid.shape}")
    raw = enc.to_raw(values)
    header = {
        "format": FORMAT,
        "version": VERSION,
        "width": grid.width,
        "height": grid.height,
        "dtype": "int16",
        "byte_order": "little",
        "row_order": "north-to-south",
        "rows": "web-mercator",
        "bbox": grid.bbox.as_list(),
        "nodata": NODATA,
        "scale": enc.scale,
        "offset": enc.offset,
        "transform": enc.transform,
        "units": enc.units,
        **(meta or {}),
    }
    # mtime=0 → identical input gives identical bytes (idempotent, cache-friendly).
    return gzip.compress(raw.tobytes(), compresslevel=9, mtime=0), header


def decode(data: bytes, header: dict[str, Any]) -> np.ndarray:
    """Inverse of `encode` (accepts gzip or already-inflated bytes)."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    raw = np.frombuffer(data, dtype="<i2").reshape(header["height"], header["width"])
    enc = Encoding(header["scale"], header["offset"], header["units"], header["transform"])
    return enc.from_raw(raw)
