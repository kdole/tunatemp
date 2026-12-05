"""HF radar totals from NDBC's THREDDS OPeNDAP server (`hfradar_uswc_6km`), the upstream that
ERDDAP's `ucsdHfrW6` aggregates. A different server and software stack from the PFEG ERDDAPs
(no ERDDAP IP blacklist, no dataset reloads), and its newest hour was 1–4 h ahead of
CoastWatch's on 2026-12-05.

THREDDS offers no NetCDF subset service here, so this speaks plain DAP2: one `.dods` request for
the axes, one for the subset (by index). The response is a DDS text header, `Data:`, then XDR
arrays. Quirk: the server is load-balanced over backends whose aggregations differ by a few
hours (2026-12-05: one ended at 23Z, the others at 02Z), so the index ranges from the axis
request can land a few hours off on the data request. We use the times that come back with the
data (the Grid's time map) and keep only the hours in the window.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

import httpx
import numpy as np
import xarray as xr

from tunatemp.config import BBox

URL = "https://dods.ndbc.noaa.gov/thredds/dodsC/hfradar_uswc_6km"
SERVER = "https://dods.ndbc.noaa.gov/thredds"
FILL = -32767  # u, v `_FillValue`
SCALE = 0.01  # u, v `scale_factor` (m s-1)
MARGIN_H = 6  # extra hours requested at each end, in case this backend's axis is shifted

_XDR = {  # DAP2 type → numpy big-endian dtype on the wire (16-bit ints travel as 32-bit)
    "Int16": ">i4",
    "UInt16": ">u4",
    "Int32": ">i4",
    "UInt32": ">u4",
    "Float32": ">f4",
    "Float64": ">f8",
}
_DECL = re.compile(r"^\s*(\w+)\s+(\w+)((?:\s*\[[^\]]+\])*)\s*;\s*$")
_DIM = re.compile(r"\[\s*(?:\w+\s*=\s*)?(\d+)\s*\]")


def parse_dods(body: bytes) -> list[tuple[str, np.ndarray]]:
    """Every array in a DAP2 `.dods` response, in wire order, as (name, values). A Grid gives
    its array then its maps. Only numeric arrays (no strings, bytes or sequences)."""
    i = body.find(b"\nData:\n")
    if i < 0:
        raise ValueError(f"not a DAP2 data response: {body[:200]!r}")
    dds, data = body[:i].decode("ascii", "replace"), body[i + 7 :]
    out: list[tuple[str, np.ndarray]] = []
    pos = 0
    for line in dds.splitlines():
        m = _DECL.match(line)
        if not m:
            continue  # Dataset {, Grid {, ARRAY:, MAPS:, closing braces
        typ, name, dims = m.groups()
        if typ not in _XDR:
            raise ValueError(f"unsupported DAP2 type {typ} for {name}")
        shape = tuple(int(n) for n in _DIM.findall(dims))
        n = int(np.prod(shape)) if shape else 1
        if shape:  # arrays carry their length twice before the values
            n1, n2 = np.frombuffer(data, ">u4", 2, pos)
            if n1 != n or n2 != n:
                raise ValueError(f"{name}: header says {n} values, data says {n1}/{n2}")
            pos += 8
        dt = np.dtype(_XDR[typ])
        vals = np.frombuffer(data, dt, n, pos).reshape(shape)
        pos += n * dt.itemsize
        out.append((name, vals.astype(dt.newbyteorder("="))))
    if pos != len(data):
        raise ValueError(f"DAP2 response has {len(data) - pos} unread bytes")
    return out


def _get(client: httpx.Client, query: str, what: str) -> list[tuple[str, np.ndarray]]:
    from tunatemp.sources import erddap

    r = erddap._get(client, f"{URL}.dods?{query}", f"NDBC {what}")
    return parse_dods(r.content)


def _range(axis: np.ndarray, lo: float, hi: float) -> tuple[int, int]:
    """First and last index of an ascending axis inside [lo, hi]."""
    idx = np.nonzero((axis >= lo) & (axis <= hi))[0]
    if idx.size == 0:
        raise RuntimeError(f"NDBC HF radar axis has no value in [{lo}, {hi}]")
    return int(idx[0]), int(idx[-1])


def _subset(t0: int, t1: int, y0: int, y1: int, x0: int, x1: int) -> str:
    sel = f"[{t0}:1:{t1}][{y0}:1:{y1}][{x0}:1:{x1}]"
    return f"u{sel},v{sel}"


def axis_size_from_error(text: str) -> int | None:
    """The axis size in THREDDS's out-of-range error ("stop >= size: 2195:2191" → 2191)."""
    m = re.search(r"stop\s*>=\s*size:\s*\d+\s*:\s*(\d+)", text)
    return int(m.group(1)) if m else None


def _seconds(t: datetime) -> int:
    """Epoch seconds; a naive datetime is taken as UTC."""
    return int((t if t.tzinfo else t.replace(tzinfo=UTC)).timestamp())


def fetch(
    bbox: BBox, start: datetime, end: datetime, client: httpx.Client | None = None
) -> tuple[xr.Dataset, datetime]:
    """Hours in (start, end] over `bbox`, as a Dataset shaped like ERDDAP's `ucsdHfrW6` subset:
    `water_u`, `water_v` (m s-1, NaN = no data) on (time, latitude, longitude), ascending axes.
    Also returns the newest hour the server advertised (for the caller's log)."""
    from tunatemp.sources import erddap

    own = client is None
    client = client or erddap._client()
    try:
        axes = dict(_get(client, "time,lat,lon", "axes"))
        t, lat, lon = axes["time"], axes["lat"], axes["lon"]
        if t.size == 0 or np.any(np.diff(t) <= 0):
            raise RuntimeError("NDBC HF radar time axis is empty or not ascending")
        newest = datetime.fromtimestamp(int(t[-1]), UTC)
        s, e = _seconds(start), _seconds(end)
        inside = np.nonzero((t > s) & (t <= e))[0]
        if inside.size == 0:
            raise RuntimeError(
                f"NDBC HF radar has no hour in ({start:%Y-%m-%dT%H}Z, {end:%Y-%m-%dT%H}Z]; "
                f"newest {newest:%Y-%m-%dT%H}Z"
            )
        t0 = max(int(inside[0]) - MARGIN_H, 0)
        t1 = min(int(inside[-1]) + MARGIN_H, t.size - 1)
        y0, y1 = _range(lat, bbox.lat_min, bbox.lat_max)
        x0, x1 = _range(lon, bbox.lon_min, bbox.lon_max)
        try:
            got = _get(client, _subset(t0, t1, y0, y1, x0, x1), "u, v")
        except httpx.HTTPStatusError as err:
            # A backend with a shorter time axis rejects indices past its end and says its size
            # ("Bad Projection Request: stop >= size: 2195:2191"): ask again within it.
            size = axis_size_from_error(err.response.text) if err.response is not None else None
            if size is None or size - 1 < t0:
                raise
            got = _get(client, _subset(t0, min(t1, size - 1), y0, y1, x0, x1), "u, v")
    finally:
        if own:
            client.close()
    return to_dataset(got, s, e), newest


def to_dataset(arrays: list[tuple[str, np.ndarray]], s: int, e: int) -> xr.Dataset:
    """The `u` and `v` Grids of a `.dods` response → Dataset with the hours in (s, e] (epoch
    seconds), using the time map that came with the data."""
    grids: dict[str, dict[str, np.ndarray]] = {}
    current = None
    for name, vals in arrays:
        if name in ("u", "v"):
            current = grids.setdefault(name, {"data": vals})
        elif current is not None and name in ("time", "lat", "lon"):
            current[name] = vals
    if set(grids) != {"u", "v"}:
        raise RuntimeError(f"NDBC response lacks u or v (got {sorted(grids)})")
    u, v = grids["u"], grids["v"]
    for k in ("time", "lat", "lon"):
        if not np.array_equal(u[k], v[k]):
            raise RuntimeError(f"NDBC u and v came back on different {k} axes")
    keep = (u["time"] > s) & (u["time"] <= e)
    if not keep.any():
        raise RuntimeError("NDBC returned no hour inside the window (backend axis shifted?)")

    def scaled(a: np.ndarray) -> np.ndarray:
        return np.where(a == FILL, np.nan, a * SCALE)[keep]

    times = u["time"][keep].astype("datetime64[s]").astype("datetime64[ns]")
    dims = ("time", "latitude", "longitude")
    return xr.Dataset(
        {"water_u": (dims, scaled(u["data"])), "water_v": (dims, scaled(v["data"]))},
        coords={
            "time": times,
            "latitude": u["lat"].astype(float),
            "longitude": u["lon"].astype(float),
        },
    )
