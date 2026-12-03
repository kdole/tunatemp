# %% [markdown]
# # Phase 0 — measured latency (observation → available) for NASA-catalogued sources
#   uv run python notebooks/phase0_latency.py [days]
# Uses CMR granule metadata (no login): latency = catalogue insert time − observation end.
# Only granules over our bbox count. ERDDAP / CMEMS have no insert times; see data-sources.md.

# %%
from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from collections import Counter
from datetime import UTC, datetime, timedelta

import numpy as np

from tunatemp.config import load_config

CMR = "https://cmr.earthdata.nasa.gov/search/granules.umm_json"
SOURCES = [
    "VIIRS_N20-STAR-L3U-v2.80",
    "N21-VIIRS-L3U-ACSPO-v2.80",
    "G18-ABI-L3C-ACSPO-v2.90",
    "PACE_OCI_L3M_BGC_NRT",
]


def ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def granules(short_name: str, days: int, bbox: str) -> list[dict]:
    now = datetime.now(UTC)
    out, page = [], 1
    while True:
        q = urllib.parse.urlencode(
            {
                "short_name": short_name,
                "bounding_box": bbox,
                "temporal": f"{(now - timedelta(days=days)):%Y-%m-%dT%H:%M:%SZ},",
                "page_size": 2000,
                "page_num": page,
            }
        )
        with urllib.request.urlopen(f"{CMR}?{q}", timeout=120) as r:
            items = json.load(r)["items"]
        out += items
        if len(items) < 2000:
            return out
        page += 1


def latency_hours(g: dict) -> tuple[float, datetime] | None:
    umm = g["umm"]
    end = umm["TemporalExtent"]["RangeDateTime"].get("EndingDateTime")
    dates = {d["Type"]: d["Date"] for d in umm.get("ProviderDates", [])}
    ins = dates.get("Insert") or dates.get("Create") or g["meta"].get("revision-date")
    if not end or not ins:
        return None
    return (ts(ins) - ts(end)).total_seconds() / 3600, ts(end)


def main() -> None:
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 7
    b = load_config().bbox
    bbox = f"{b.lon_min},{b.lat_min},{b.lon_max},{b.lat_max}"
    for sn in SOURCES:
        gs = granules(sn, days, bbox)
        lat = [x for x in (latency_hours(g) for g in gs) if x]
        if not lat:
            print(f"\n## {sn}: no granules")
            continue
        h = np.array([x[0] for x in lat])
        print(f"\n## {sn}: {len(h)} granules over the bbox in {days} days")
        print(
            f"  latency h: p10 {np.percentile(h, 10):.1f}  median {np.median(h):.1f}  "
            f"p90 {np.percentile(h, 90):.1f}  max {h.max():.1f}"
        )
        # When are the observations (UTC hour)? Helps choose cron times.
        hours = Counter(x[1].hour for x in lat)
        print("  observation hours UTC:", dict(sorted(hours.items())))


if __name__ == "__main__":
    main()
