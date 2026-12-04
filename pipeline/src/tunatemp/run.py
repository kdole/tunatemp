"""One pipeline run for one hour: build each layer group, encode, publish.

Each layer group is tried up to `attempts` times; one that still fails is recorded as
`status: missing` in the manifest and never blocks the others. The run publishes only if at
least one SST group succeeded (ARCHITECTURE §Failure handling).

Each group also has a wall-clock limit (config `run:`), and the run stops starting groups once
its budget is used, so a hung source can't run into the Actions job timeout and lose the layers
that did succeed (2026-12-04 18Z). A summary of every group (status, time, error) is printed,
written to the Actions job summary and stored in the manifest run entry as `info`.
"""

from __future__ import annotations

import gzip
import json
import os
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from tunatemp import valuegrid as vg
from tunatemp.config import Config
from tunatemp.grid import display_grid, open_sea_mask
from tunatemp.layers import GROUPS, Context, Layer, Vector
from tunatemp.publish import Store, publish_run
from tunatemp.util import describe_error, log, with_retries

# Below this many seconds left in the budget a group isn't started.
MIN_GROUP_S = 15.0


@dataclass(frozen=True)
class Limits:
    budget_s: float = 840.0  # stop starting groups after this (job timeout is 20 min)
    group_timeout_s: float = 240.0
    sst_timeout_s: float = 420.0

    @classmethod
    def from_config(cls, raw: dict[str, Any]) -> Limits:
        r = raw.get("run") or {}
        d = cls()
        return cls(
            budget_s=float(r.get("budget_s", d.budget_s)),
            group_timeout_s=float(r.get("group_timeout_s", d.group_timeout_s)),
            sst_timeout_s=float(r.get("sst_timeout_s", d.sst_timeout_s)),
        )


class GroupTimeout(TimeoutError):
    pass


def call_with_timeout(fn: Callable[[], Any], timeout_s: float, name: str) -> Any:
    """Run `fn` in a daemon thread; raise GroupTimeout if it hasn't returned in `timeout_s`.
    The thread can't be killed: it's abandoned (the CLI exits with os._exit if any are left)."""
    out: dict[str, Any] = {}

    def target() -> None:
        try:
            out["value"] = fn()
        except BaseException as e:  # noqa: BLE001 — re-raised in the caller
            out["error"] = e

    t = threading.Thread(target=target, name=f"group-{name}", daemon=True)
    t.start()
    t.join(timeout_s)
    if t.is_alive():
        raise GroupTimeout(f"{name} still running after {timeout_s:.0f}s; abandoned")
    if "error" in out:
        raise out["error"]
    return out["value"]


def ci_run_url() -> str | None:
    env = os.environ
    if env.get("GITHUB_RUN_ID") and env.get("GITHUB_REPOSITORY"):
        server = env.get("GITHUB_SERVER_URL", "https://github.com")
        return f"{server}/{env['GITHUB_REPOSITORY']}/actions/runs/{env['GITHUB_RUN_ID']}"
    return None


def summarize(at: datetime, groups: dict[str, dict[str, Any]], total_s: float, outcome: str) -> str:
    """Markdown table of the run's groups; also printed to the log."""
    lines = [
        f"### tunatemp run {at:%Y-%m-%dT%HZ}: {outcome} in {total_s:.0f}s",
        "",
        "| group | status | time | detail |",
        "|---|---|---|---|",
    ]
    for name, g in groups.items():
        detail = (g.get("error") or g.get("note") or "").replace("|", "/").replace("\n", " ")
        lines.append(f"| {name} | {g['status']} | {g['s']:.0f}s | {detail[:400]} |")
    return "\n".join(lines)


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
    limits = Limits.from_config(cfg.raw)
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
    report: dict[str, dict[str, Any]] = {}
    sst_ok = False
    for name in names:
        fn, is_sst = group_fns[name]
        g0 = time.monotonic()
        tries = 1 if getattr(fn, "retries_inside", False) else attempts
        left = limits.budget_s - (g0 - t0)
        timeout = min(limits.sst_timeout_s if is_sst else limits.group_timeout_s, left)
        try:
            if left < MIN_GROUP_S:
                raise GroupTimeout(f"not started: run budget of {limits.budget_s:.0f}s used up")
            layers = call_with_timeout(
                lambda fn=fn, tries=tries: with_retries(
                    lambda: fn(ctx), attempts=tries, sleep=sleep
                ),
                timeout,
                name,
            )
        except Exception as e:  # noqa: BLE001
            if not isinstance(e, GroupTimeout):
                traceback.print_exc()
            err = describe_error(e, 500)
            log(f"{name}: FAILED after {time.monotonic() - g0:.0f}s: {err}", "warning")
            report[name] = {"status": "missing", "s": time.monotonic() - g0, "error": err}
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
        report[name] = {"status": "ok", "s": time.monotonic() - g0, "note": _note(layers)}

    if not sst_ok:
        log("no SST layer succeeded; not publishing", "error")
        _report(summarize(at, report, time.monotonic() - t0, "NOT published"))
        return 1
    region = {
        "name": cfg["region"]["name"],
        "bbox": cfg.bbox.as_list(),
        "home_port": cfg["region"]["home_port"],
    }
    info: dict[str, Any] = {
        "duration_s": round(time.monotonic() - t0, 1),
        "groups": {k: {"status": v["status"], "s": round(v["s"], 1)} for k, v in report.items()},
    }
    if url := ci_run_url():
        info["ci_run"] = url
    manifest = publish_run(
        store,
        at,
        files,
        entries,
        region,
        int(cfg["publish"]["retention_days"]),
        datetime.now(UTC),
        info=info,
    )
    prefix = next(r["prefix"] for r in manifest["runs"] if r["t"] == f"{at:%Y-%m-%dT%HZ}")
    log(
        f"published {len(files)} files to {store.describe()}/{prefix} "
        f"({len(manifest['runs'])} runs in manifest) in {time.monotonic() - t0:.1f}s"
    )
    missing = sum(1 for g in report.values() if g["status"] != "ok")
    outcome = f"published, {missing} of {len(report)} groups missing" if missing else "published"
    _report(summarize(at, report, time.monotonic() - t0, outcome))
    return 0


def _note(layers: list[Layer | Vector]) -> str:
    """Source problems a group survived (e.g. SST without GOES), for the summary."""
    notes = []
    for layer in layers:
        errs = layer.meta.get("source_errors")
        if errs:
            notes += [f"{k} failed: {v}" for k, v in errs.items()]
        found = layer.meta.get("granules_found") or {}
        notes += [f"{k} {v} granules" for k, v in found.items() if k.endswith("_failed")]
    return "; ".join(dict.fromkeys(notes))


def _report(md: str) -> None:
    print(md, flush=True)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a") as f:
            f.write(md + "\n")
