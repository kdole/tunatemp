"""Live buoy readings (ADR-029): the newest water temperature, wind and waves at each NDBC
station in the region, from NDBC's per-station 5-day files (`data/5day2/<id>_5day.txt`, ~70 KB,
10-min rows newest first).

Not NDBC's all-stations `latest_obs.txt`: that holds only each station's newest row, and the
newest row often lacks water temperature (2026-12-05: 46026's newest row had no WTMP, the row
10 min earlier did). Here each reading is the newest valid value, with its own time.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

MISSING = "MM"
FIVE_DAY = "https://www.ndbc.noaa.gov/data/5day2/{id}_5day.txt"
STATIONS = "https://www.ndbc.noaa.gov/activestations.xml"
# Readings older than this (hours before the run) are left out.
MAX_AGE_H = 6.0
# Wave period/direction missing from the newest wave row (46026 alternates rows with and without
# DPD) come from the newest row that has them, at most this much older.
WAVE_FILL_H = 1.0
# 24 h water-temperature change: the reading closest to 24 h before the newest, within this.
CHANGE_TOLERANCE_H = 1.5


def parse_5day(text: str) -> list[dict[str, Any]]:
    """Rows of an NDBC standard-meteorological text file as dicts: `t` (UTC datetime) and each
    column by its header name (float, or None for 'MM'). Newest first, as NDBC writes them."""
    lines = text.splitlines()
    if not lines or not lines[0].startswith("#"):
        raise ValueError(f"not an NDBC text file: {text[:120]!r}")
    cols = lines[0].lstrip("#").split()
    rows = []
    for line in lines[1:]:
        if line.startswith("#") or not line.strip():
            continue
        parts = line.split()
        if len(parts) != len(cols):
            continue
        r = dict(zip(cols, parts, strict=True))
        try:
            t = datetime(
                int(r["YY"]), int(r["MM"]), int(r["DD"]), int(r["hh"]), int(r["mm"]), tzinfo=UTC
            )
        except (KeyError, ValueError):
            continue
        row: dict[str, Any] = {"t": t}
        for c in cols[5:]:
            v = r[c]
            row[c] = None if v == MISSING else float(v)
        rows.append(row)
    rows.sort(key=lambda r: r["t"], reverse=True)
    return rows


def _iso(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%MZ")


def _newest(rows: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
    return next((r for r in rows if r.get(key) is not None), None)


def latest(
    rows: list[dict[str, Any]], at: datetime, max_age_h: float = MAX_AGE_H
) -> dict[str, Any]:
    """Newest valid readings at or before `at` and no older than `max_age_h`, as GeoJSON
    properties (internal units: °C, m/s, m, s, degrees *from*, as NDBC reports them):

    - water: `wtmp_c`, `wtmp_t`, `wtmp_change_24h_c` (vs. the reading ~24 h earlier)
    - wind (from one row): `wspd_m_s`, `wdir_deg`, `gst_m_s`, `wind_t`
    - waves: `wvht_m`, `wave_t` from the newest row with a height; `dpd_s` (dominant period)
      and `mwd_deg` from that row, or the newest row ≤ `WAVE_FILL_H` older that has them
    - air: `atmp_c`, `atmp_t`

    Empty dict if nothing qualifies.
    """
    oldest = at - timedelta(hours=max_age_h)
    ok = [r for r in rows if oldest <= r["t"] <= at]
    out: dict[str, Any] = {}
    w = _newest(ok, "WTMP")
    if w:
        out["wtmp_c"] = w["WTMP"]
        out["wtmp_t"] = _iso(w["t"])
        target = w["t"] - timedelta(hours=24)
        near = [
            r
            for r in rows
            if r.get("WTMP") is not None
            and abs((r["t"] - target).total_seconds()) <= CHANGE_TOLERANCE_H * 3600
        ]
        if near:
            prev = min(near, key=lambda r: abs((r["t"] - target).total_seconds()))
            out["wtmp_change_24h_c"] = round(w["WTMP"] - prev["WTMP"], 2)
    wind = _newest(ok, "WSPD")
    if wind:
        out.update(
            {"wspd_m_s": wind["WSPD"], "wdir_deg": wind.get("WDIR"), "gst_m_s": wind.get("GST")}
        )
        out["wind_t"] = _iso(wind["t"])
    wave = _newest(ok, "WVHT")
    if wave:
        near = [r for r in ok if wave["t"] - timedelta(hours=WAVE_FILL_H) <= r["t"] <= wave["t"]]
        out["wvht_m"] = wave["WVHT"]
        for key, col in (("dpd_s", "DPD"), ("mwd_deg", "MWD")):
            src = _newest(near, col)
            if src:
                out[key] = src[col]
        out["wave_t"] = _iso(wave["t"])
    air = _newest(ok, "ATMP")
    if air:
        out["atmp_c"] = air["ATMP"]
        out["atmp_t"] = _iso(air["t"])
    return {k: v for k, v in out.items() if v is not None and not _nan(v)}


def _nan(v: Any) -> bool:
    return isinstance(v, float) and math.isnan(v)


def newest_time(props: dict[str, Any]) -> str | None:
    """The newest of a station's reading times (ISO strings sort chronologically)."""
    ts = [v for k, v in props.items() if k.endswith("_t")]
    return max(ts) if ts else None
