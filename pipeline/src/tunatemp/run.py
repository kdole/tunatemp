"""One pipeline run for one hour: build each layer group, encode, publish.

Each layer group is tried up to `attempts` times; one that still fails is recorded as
`status: missing` in the manifest and never blocks the others. The run publishes only if at
least one SST group succeeded (ARCHITECTURE §Failure handling).
"""

from __future__ import annotations

import gzip
import json
import time
import traceback
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from tunatemp import valuegrid as vg
from tunatemp.config import Config
from tunatemp.grid import display_grid, open_sea_mask
from tunatemp.layers import GROUPS, Context, Layer, Vector
from tunatemp.publish import Store, publish_run
from tunatemp.util import log, with_retries


def run(
    cfg: Config,
    at: datetime,
    store: Store,
    groups: list[str] | None = None,
    group_fns: dict[str, tuple[Callable[[Context], list[Layer | Vector]], bool]] | None = None,
    attempts: int = 3,
    sleep=time.sleep,
) -> int:
    """Returns a process exit code: 0 published, 1 nothing published."""
    group_fns = group_fns or GROUPS
    names = groups or list(group_fns)
    unknown = set(names) - set(group_fns)
    if unknown:
        raise ValueError(f"unknown layer groups {sorted(unknown)}; known: {sorted(group_fns)}")

    t0 = time.monotonic()
    grid = display_grid(cfg)
    try:
        sea = open_sea_mask(cfg, grid.lon, grid.lat)
    except Exception as e:  # noqa: BLE001 — the mask only feeds statistics
        log(f"open-sea mask unavailable ({e}); skipping clear_frac/range", "warning")
        sea = None
    ctx = Context(cfg=cfg, at=at, grid=grid, sea=sea, attempts=attempts, sleep=sleep)
    log(f"run {at:%Y-%m-%dT%HZ}: grid {grid.width}x{grid.height}, groups {names}")

    files: dict[str, tuple[bytes, str, str | None]] = {}
    entries: dict[str, dict[str, Any]] = {}
    sst_ok = False
    for name in names:
        fn, is_sst = group_fns[name]
        g0 = time.monotonic()
        tries = 1 if getattr(fn, "retries_inside", False) else attempts
        try:
            layers = with_retries(lambda fn=fn: fn(ctx), attempts=tries, sleep=sleep)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            log(f"{name}: FAILED after {tries} attempt(s): {type(e).__name__}: {e}", "warning")
            err = f"{type(e).__name__}: {e}"[:300]
            entries[name] = {"status": "missing", "error": err}
            names_fn = getattr(fn, "layer_names", None)
            for layer_name in names_fn(cfg) if names_fn else []:
                entries[layer_name] = {"status": "missing", "group": name, "error": err}
            continue
        sst_ok |= is_sst
        for layer in layers:
            if isinstance(layer, Vector):
                body = json.dumps(layer.geojson, separators=(",", ":")).encode()
                data = gzip.compress(body, compresslevel=9, mtime=0)
                files[f"{layer.name}.geojson"] = (data, "application/geo+json", "gzip")
                entries[layer.name] = {
                    "status": "ok",
                    "group": name,
                    "geojson": f"{{prefix}}{layer.name}.geojson",
                    **layer.meta,
                }
                log(
                    f"{name}: {layer.name} {layer.meta.get('features')} features, "
                    f"{len(data) / 1024:.0f} KB"
                )
                continue
            data, header = vg.encode(layer.values, layer.enc, grid, {"layer": layer.name})
            header.update(layer.meta)
            files[f"{layer.name}.grid.bin"] = (data, "application/octet-stream", "gzip")
            files[f"{layer.name}.grid.json"] = (
                json.dumps(header).encode(),
                "application/json",
                None,
            )
            entries[layer.name] = {
                "status": "ok",
                "group": name,
                "grid": f"{{prefix}}{layer.name}.grid.bin",
                "header": f"{{prefix}}{layer.name}.grid.json",
                "units": layer.enc.units,
                **layer.meta,
            }
            when = layer.meta.get("data_time") or layer.meta.get("data_date")
            log(
                f"{name}: {layer.name} newest data {when}, "
                f"clear {layer.meta.get('clear_frac')}, {len(data) / 1024:.0f} KB"
            )
        log(f"{name}: done in {time.monotonic() - g0:.1f}s")

    if not sst_ok:
        log("no SST layer succeeded; not publishing", "error")
        return 1
    region = {
        "name": cfg["region"]["name"],
        "bbox": cfg.bbox.as_list(),
        "home_port": cfg["region"]["home_port"],
    }
    manifest = publish_run(
        store, at, files, entries, region, int(cfg["publish"]["retention_days"]), datetime.now(UTC)
    )
    prefix = next(r["prefix"] for r in manifest["runs"] if r["t"] == f"{at:%Y-%m-%dT%HZ}")
    log(
        f"published {len(files)} files to {store.describe()}/{prefix} "
        f"({len(manifest['runs'])} runs in manifest) in {time.monotonic() - t0:.1f}s"
    )
    return 0
