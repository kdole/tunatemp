"""Load and validate pipeline/config.yaml."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config.yaml"


@dataclass(frozen=True)
class BBox:
    lon_min: float
    lat_min: float
    lon_max: float
    lat_max: float

    def __post_init__(self) -> None:
        if not (-180 <= self.lon_min < self.lon_max <= 180):
            raise ValueError(f"bad longitude range {self.lon_min}..{self.lon_max} (use -180..180)")
        if not (-90 <= self.lat_min < self.lat_max <= 90):
            raise ValueError(f"bad latitude range {self.lat_min}..{self.lat_max}")

    def as_list(self) -> list[float]:
        """[west, south, east, north], the GeoJSON / manifest order."""
        return [self.lon_min, self.lat_min, self.lon_max, self.lat_max]


@dataclass(frozen=True)
class Config:
    bbox: BBox
    raw: dict[str, Any]

    def __getitem__(self, key: str) -> Any:
        return self.raw[key]


def load_config(path: str | Path | None = None) -> Config:
    path = Path(path) if path else DEFAULT_CONFIG_PATH
    with open(path) as f:
        raw = yaml.safe_load(f)
    bbox = BBox(**{k: float(v) for k, v in raw["region"]["bbox"].items()})
    return Config(bbox=bbox, raw=raw)
