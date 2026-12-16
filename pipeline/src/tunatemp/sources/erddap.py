"""ERDDAP griddap access: dataset metadata and bbox/time subset requests.

ERDDAP datasets differ in dimension order, latitude direction and longitude convention
(-180..180 vs 0..360). We read the dataset's /info/ metadata and build the subset
query from it rather than assuming.
"""

from __future__ import annotations

import re
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

import httpx
import xarray as xr

from tunatemp.config import BBox
from tunatemp.util import NoRetry, describe_error, log

# NOAA SWFSC ERD runs two public ERDDAPs with the same NRT datasets under the same IDs (MUR,
# HF radar; checked 2026-12-04: same newest times). Separate servers, separate blacklists; upwell
# has no `goes_west`. ADR-024.
PFEG = (
    "https://coastwatch.pfeg.noaa.gov/erddap",
    "https://upwell.pfeg.noaa.gov/erddap",
)
TIMEOUT = httpx.Timeout(30.0, connect=15.0, read=180.0)
# Per-process (= per-run) host health. A host that answers 403 (CoastWatch's IP blacklist, which
# hits shared GitHub runner IPs, 2026-12-04) or fails to connect this many requests in a row is
# skipped for the rest of the run instead of costing every later layer group its retries.
HOST_DOWN_AFTER = 3


@dataclass
class _Host:
    fails: int = 0  # connection failures in a row
    down: str | None = None  # why the host is skipped for the rest of the run


_hosts: dict[str, _Host] = {}
USER_AGENT = "tunatemp-pipeline (+https://tunatemp.com)"

LAT_NAMES = {"latitude", "lat"}
LON_NAMES = {"longitude", "lon"}


@dataclass
class Dimension:
    name: str
    actual_range: tuple[float, float] | None = None  # (first, last) as ERDDAP reports min, max
    descending: bool = False


@dataclass
class DatasetInfo:
    server: str
    dataset_id: str
    dimensions: list[Dimension]
    variables: dict[str, list[str]] = field(default_factory=dict)  # var -> its dimension names
    attributes: dict[str, str] = field(default_factory=dict)  # NC_GLOBAL attributes

    def dim(self, names: set[str]) -> Dimension | None:
        return next((d for d in self.dimensions if d.name in names), None)

    @property
    def lon360(self) -> bool:
        # Some -180..180 grids overshoot slightly at cell edges (e.g. max 180.01875), so
        # only call it 0..360 when the max is well past 180.
        lon = self.dim(LON_NAMES)
        return bool(lon and lon.actual_range and lon.actual_range[1] > 190)

    @property
    def time_coverage_end(self) -> datetime | None:
        t = self.dim({"time"})
        if t is None or t.actual_range is None:
            return None
        return datetime.fromtimestamp(t.actual_range[1], tz=UTC)


def _parse_range(value: str) -> tuple[float, float]:
    lo, hi = (float(x) for x in value.split(","))
    return lo, hi


def parse_info(server: str, dataset_id: str, info_json: dict) -> DatasetInfo:
    """Parse ERDDAP's /info/<id>/index.json table into a DatasetInfo."""
    cols = info_json["table"]["columnNames"]
    i_type, i_var, i_attr, i_val = (
        cols.index(c) for c in ("Row Type", "Variable Name", "Attribute Name", "Value")
    )
    dims: dict[str, Dimension] = {}
    order: list[str] = []
    variables: dict[str, list[str]] = {}
    global_attrs: dict[str, str] = {}
    for row in info_json["table"]["rows"]:
        rtype, var, attr, val = row[i_type], row[i_var], row[i_attr], row[i_val]
        if rtype == "dimension":
            dims[var] = Dimension(var)
            order.append(var)
        elif rtype == "variable":
            # Value column lists the variable's dimensions, e.g. "time, latitude, longitude"
            variables[var] = [d.strip() for d in str(val).split(",") if d.strip()]
        elif rtype == "attribute" and var == "NC_GLOBAL":
            global_attrs[attr] = val
        elif rtype == "attribute" and var in dims and attr == "actual_range":
            dims[var].actual_range = _parse_range(val)
    # actual_range is (min, max) and says nothing about direction; fetch_info sets
    # `descending` from the first axis value.
    return DatasetInfo(server, dataset_id, [dims[n] for n in order], variables, global_attrs)


def only_noaa(request: httpx.Request) -> None:
    """Request hook, run for redirects too: a redirect can't send us to another site or to plain
    HTTP, whose answer would go to the netCDF library."""
    url = request.url
    if url.scheme != "https" or not url.host.endswith(".noaa.gov"):
        raise NoRetry(f"refused a request outside https://*.noaa.gov: {url.scheme}://{url.host}")


def _client() -> httpx.Client:
    # IPv4 only: CoastWatch has an AAAA record but GitHub runners have no IPv6 route, so a failed
    # IPv4 connect used to surface as "[Errno 101] Network is unreachable" (the IPv6 attempt's
    # error) instead of the real timeout.
    return httpx.Client(
        timeout=TIMEOUT,
        headers={"User-Agent": USER_AGENT},
        follow_redirects=False,  # _get follows them, checking each host
        transport=httpx.HTTPTransport(local_address="0.0.0.0"),
        event_hooks={"request": [only_noaa]},
    )


def reset_hosts() -> None:
    _hosts.clear()


MAX_REDIRECTS = 5


def _get(client: httpx.Client, url: str, what: str) -> httpx.Response:
    """GET with the host health check above; raises like `check` on HTTP errors.

    Redirects are followed here, not by httpx, so each hop gets the check: upwell answers
    griddap requests with a 302 to CoastWatch (2026-12-14), and with CoastWatch down the
    "fallback" used to wait out a CoastWatch connect timeout on every attempt (~90 s per run).
    """
    for _ in range(MAX_REDIRECTS + 1):
        r = _get_one(client, url, what)
        if not (r.is_redirect and "location" in r.headers):
            break
        url = str(r.url.join(r.headers["location"]))
    else:
        raise NoRetry(f"{what}: more than {MAX_REDIRECTS} redirects [GET {url}]")
    try:
        check(r, what)
    except httpx.HTTPStatusError as e:
        if r.status_code == 403:
            _hosts[r.url.host].down = f"refused us with 403 ({e})"[:400]
            raise NoRetry(f"{e} [GET {url}]") from e
        if r.status_code == 404 and "unknown datasetid" in r.text.lower():
            # The dataset is being reloaded on this server (ucsdHfrW6, 2026-12-04 10Z and 21Z);
            # retrying in 10–30 s didn't help. Another server is the way out.
            raise NoRetry(f"{e} [GET {url}]") from e
        raise
    return r


def _get_one(client: httpx.Client, url: str, what: str) -> httpx.Response:
    """One request, no redirects, counted against its host's health."""
    host = httpx.URL(url).host
    h = _hosts.setdefault(host, _Host())
    if h.down:
        raise NoRetry(f"skipped {what}: {host} {h.down}")
    try:
        r = client.get(url, follow_redirects=False)
    except httpx.TransportError as e:
        h.fails += 1
        if h.fails >= HOST_DOWN_AFTER:
            h.down = f"failed {h.fails} requests in a row this run ({describe_error(e, 300)})"
            # Retrying would only be skipped too: say so now instead of after the backoff.
            raise NoRetry(f"{host} {h.down}") from e
        raise
    h.fails = 0
    return r


def from_servers[T](servers: Sequence[str], dataset_id: str, use: Callable[[DatasetInfo], T]) -> T:
    """`use(fetch_info(server, dataset_id))` on the first server where both work. Raises NoRetry
    only if every server failed with NoRetry (blacklisted, host down, dataset unknown), so the
    caller's retries are spent only when one of them might recover."""
    errors: list[tuple[str, Exception]] = []
    for server in servers:
        try:
            return use(fetch_info(server, dataset_id))
        except Exception as e:  # noqa: BLE001 — try the next server, report all at the end
            errors.append((server, e))
            if len(errors) < len(servers):
                log(
                    f"  {dataset_id}: {httpx.URL(server).host} failed "
                    f"({describe_error(e, 300)}); trying the next server"
                )
    msg = " | ".join(f"{httpx.URL(s).host}: {describe_error(e, 400)}" for s, e in errors)
    if all(isinstance(e, NoRetry) for _, e in errors):
        raise NoRetry(msg)
    raise RuntimeError(msg) from errors[-1][1]


def check(r: httpx.Response, what: str) -> None:
    """Raise on an HTTP error, keeping the start of the body and the server header in the message.

    ERDDAP explains bad queries in the body ("Error { ... message=... }"); a firewall block
    (e.g. a 403 to GitHub Actions IPs, 2026-12-04) usually says who blocked and why.
    """
    if not r.is_error:
        return
    body = re.sub(r"<[^>]+>", " ", r.text[:2000])
    body = " ".join(body.split())[:700]
    server = r.headers.get("server", "?")
    raise httpx.HTTPStatusError(
        f"ERDDAP {r.status_code} for {what} (server: {server}): {body or r.url}",
        request=r.request,
        response=r,
    )


def fetch_info(server: str, dataset_id: str, client: httpx.Client | None = None) -> DatasetInfo:
    """Fetch dataset metadata, including the direction of the latitude axis."""
    own = client is None
    client = client or _client()
    try:
        r = _get(client, f"{server.rstrip('/')}/info/{dataset_id}/index.json", f"{dataset_id} info")
        info = parse_info(server, dataset_id, r.json())
        lat = info.dim(LAT_NAMES)
        if lat is not None and lat.actual_range is not None:
            # actual_range is (min, max); the first axis value tells us the direction.
            r = _get(
                client, griddap_url(info, f"{lat.name}[0]", fmt="json"), f"{dataset_id} latitude"
            )
            first = r.json()["table"]["rows"][0][0]
            lat.descending = first > lat.actual_range[0]
        return info
    finally:
        if own:
            client.close()


def _parse_iso(t: str) -> datetime:
    dt = datetime.fromisoformat(t.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _fmt(x: float) -> str:
    return f"{x:.4f}".rstrip("0").rstrip(".")


def subset_query(
    info: DatasetInfo,
    variables: list[str],
    bbox: BBox,
    time: str | tuple[str, str] = "last",
) -> str:
    """Build the griddap query string (after '?') for `variables` within `bbox`.

    `time` is "last", an ISO time, or a (start, end) pair of ISO times. A range end at or after
    the dataset's newest time becomes "(last)": ERDDAP rejects ranges past the axis maximum, and
    "everything up to now" is the normal request for near-real-time data.
    Non-spatial, non-time dimensions (altitude, zlev, depth) take their first index.
    """
    lon_min, lon_max = bbox.lon_min, bbox.lon_max
    if info.lon360:
        if lon_min < 0 <= lon_max:
            raise ValueError("bbox crosses the prime meridian; not supported for 0..360 datasets")
        lon_min, lon_max = lon_min % 360, lon_max % 360

    parts = []
    for var in variables:
        dims = info.variables.get(var) or [d.name for d in info.dimensions]
        constraint = ""
        for name in dims:
            dim = next((d for d in info.dimensions if d.name == name), Dimension(name))
            if name == "time":
                if time == "last":
                    constraint += "[(last)]"
                elif isinstance(time, tuple):
                    end = time[1]
                    newest = info.time_coverage_end
                    # At the newest time too: upwell's metadata can name a newer time than its
                    # axis holds (ucsdHfrW6, 2026-12-04: 20Z advertised, data to 17Z), and an
                    # explicit time past the axis is an error where "(last)" isn't.
                    if newest is not None and _parse_iso(end) >= newest:
                        end = "last"
                    constraint += f"[({time[0]}):({end})]"
                else:
                    constraint += f"[({time})]"
            elif name in LAT_NAMES:
                a, b = (
                    (bbox.lat_max, bbox.lat_min) if dim.descending else (bbox.lat_min, bbox.lat_max)
                )
                constraint += f"[({_fmt(a)}):({_fmt(b)})]"
            elif name in LON_NAMES:
                constraint += f"[({_fmt(lon_min)}):({_fmt(lon_max)})]"
            else:
                constraint += "[0]"
        parts.append(var + constraint)
    return ",".join(parts)


def griddap_url(info: DatasetInfo, query: str, fmt: str = "nc") -> str:
    # Percent-encode brackets etc.; some ERDDAP servers (Tomcat) reject them raw.
    encoded = quote(query, safe="(),:.-_")
    return f"{info.server.rstrip('/')}/griddap/{info.dataset_id}.{fmt}?{encoded}"


def to_lon180(ds: xr.Dataset) -> xr.Dataset:
    """Convert a 0..360 longitude coordinate to -180..180 and sort it."""
    lon = next((n for n in ds.coords if n in LON_NAMES), None)
    if lon is None or float(ds[lon].max()) <= 180:
        return ds
    return ds.assign_coords({lon: ((ds[lon] + 180) % 360) - 180}).sortby(lon)


def fetch_subset(
    info: DatasetInfo,
    variables: list[str],
    bbox: BBox,
    time: str | tuple[str, str] = "last",
    client: httpx.Client | None = None,
) -> xr.Dataset:
    """Download a netCDF subset and return it loaded in memory, lon in -180..180, lat ascending."""
    url = griddap_url(info, subset_query(info, variables, bbox, time))
    own = client is None
    client = client or _client()
    try:
        r = _get(client, url, info.dataset_id)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "subset.nc"
            path.write_bytes(r.content)
            with xr.open_dataset(path) as ds:
                ds = ds.load()
    finally:
        if own:
            client.close()
    ds = to_lon180(ds)
    lat = next((n for n in ds.coords if n in LAT_NAMES), None)
    return ds.sortby(lat) if lat else ds
