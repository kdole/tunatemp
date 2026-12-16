"""One pipeline run for one hour: build each layer group, encode, publish.

Each layer group is tried up to `attempts` times; one that still fails is recorded as
`status: missing` in the manifest and never blocks the others. The run publishes only if at
least one SST group succeeded (ARCHITECTURE §Failure handling).

Each group also has a wall-clock limit (config `run:`), and the run stops starting groups once
its budget is used, so a hung source can't run into the Actions job timeout and lose the layers
that did succeed (2026-12-04 18Z). A summary of every group (status, time, error) is printed,
written to the Actions job summary and stored in the manifest run entry as `info`.

A group that still fails reuses its layers from the newest earlier run that had them (an earlier
publish of the same hour included), if those are at most `run.carry_forward_h[group]` hours old
(ADR-024). The entries keep their files (immutable, kept 30 days) and get `carried_from`. Daily
products aren't downloaded at all while the day held is the newest there can be (`reuse_daily`).
"""

from __future__ import annotations

import gzip
import json
import os
import sys
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from tunatemp import valuegrid as vg
from tunatemp.config import Config
from tunatemp.grid import coast_fill_cells, display_grid, extend_to_coast, open_sea_mask
from tunatemp.layers import GROUPS, Context, Layer, Vector
from tunatemp.publish import MANIFEST_KEY, Store, publish_run, run_label
from tunatemp.util import describe_error, log, strip_queries, with_retries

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


def parse_label(t: str) -> datetime:
    return datetime.strptime(t, "%Y-%m-%dT%HZ").replace(tzinfo=UTC)


def carry_forward(
    manifest: dict[str, Any] | None, at: datetime, layer_names: list[str], max_h: float
) -> tuple[dict[str, dict[str, Any]], str] | None:
    """The entries for `layer_names` from the newest run at or before `at` where all of them
    were ok, marked `carried_from` (the run that made them, through earlier carries), if that run
    is at most `max_h` hours before `at`. Pure."""
    if not manifest or not layer_names or max_h <= 0:
        return None
    label = run_label(at)
    for r in sorted(manifest.get("runs", []), key=lambda r: r["t"], reverse=True):
        if r["t"] > label:
            continue
        found = [r.get("layers", {}).get(n) for n in layer_names]
        if not all(e and e.get("status") == "ok" for e in found):
            continue
        origin = found[0].get("carried_from") or r["t"]  # type: ignore[union-attr]
        if at - parse_label(origin) > timedelta(hours=max_h):
            return None  # older runs only have older data
        return {
            n: {**e, "carried_from": origin} for n, e in zip(layer_names, found, strict=True)
        }, origin  # type: ignore[dict-item]
    return None


def reuse_daily(
    manifest: dict[str, Any] | None,
    at: datetime,
    layer_names: list[str],
    next_day_h: float,
    refresh_every_h: int,
    code: str | None,
) -> tuple[dict[str, dict[str, Any]], str] | None:
    """The previous run's entries for a daily product's layers, if a download could bring nothing
    new: the next day's map isn't due yet, it isn't a refresh hour, and the same code (`code`, the
    git commit; None locally = never reuse) made that run. Also the data day held. Pure (ADR-042).

    The layers of a failed, carried group qualify too: the day they hold is still the newest there
    is, so they lose `carried_from`."""
    if not manifest or not layer_names or not code or at.hour % refresh_every_h == 0:
        return None
    before = [r for r in manifest.get("runs", []) if r["t"] < run_label(at)]
    prev = max(before, key=lambda r: r["t"], default=None)
    if prev is None or at - parse_label(prev["t"]) > timedelta(hours=refresh_every_h):
        return None
    if (prev.get("info") or {}).get("code") != code:
        return None
    found = [prev.get("layers", {}).get(n) or {} for n in layer_names]
    days = {e.get("data_date") for e in found}
    if any(e.get("status") != "ok" for e in found) or len(days) != 1 or None in days:
        return None
    day = days.pop()
    if at >= datetime.fromisoformat(day).replace(tzinfo=UTC) + timedelta(hours=next_day_h):
        return None
    return {
        n: {k: v for k, v in e.items() if k != "carried_from"}
        for n, e in zip(layer_names, found, strict=True)
    }, day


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
        detail = "; ".join(x for x in (g.get("note"), g.get("error")) if x)
        detail = detail.replace("|", "/").replace("\n", " ")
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
        coast = cfg["grid"].get("coast", {})
        fill = coast_fill_cells(cfg, grid.lon, grid.lat, float(coast.get("sea_band_cells", 0)))
    except Exception as e:  # noqa: BLE001 — the mask only feeds statistics
        log(f"open-sea mask unavailable ({e}); skipping clear_frac/range", "warning")
        sea = fill = None
        coast = {}
    coast_cells = float(coast.get("fill_cells", 0))
    ctx = Context(cfg=cfg, at=at, grid=grid, sea=sea, attempts=attempts, sleep=sleep, store=store)
    log(f"run {at:%Y-%m-%dT%HZ}: grid {grid.width}x{grid.height}, groups {names}")

    carry_h = {
        k: float(v) for k, v in ((cfg.raw.get("run") or {}).get("carry_forward_h") or {}).items()
    }
    daily = (cfg.raw.get("run") or {}).get("daily") or {}
    code = os.environ.get("GITHUB_SHA")
    old_manifest: dict[str, Any] | None = None
    old_loaded = False
    files: dict[str, tuple[bytes, str, str | None]] = {}
    entries: dict[str, dict[str, Any]] = {}
    report: dict[str, dict[str, Any]] = {}
    sst_ok = False
    for name in names:
        fn, is_sst = group_fns[name]
        g0 = time.monotonic()
        names_fn = getattr(fn, "layer_names", None)
        layer_names = names_fn(cfg) if names_fn else []
        # Groups asked for by name (`--layers`) always download.
        if not groups and name in daily.get("next_day_h", {}):
            if not old_loaded:
                old_manifest, old_loaded = _load_manifest(store), True
            held = reuse_daily(
                old_manifest,
                at,
                layer_names,
                float(daily["next_day_h"][name]),
                int(daily["refresh_every_h"]),
                code,
            )
            if held:
                entries.update(held[0])
                note = f"next day not due yet; kept {held[1]}"
                report[name] = {"status": "reused", "s": time.monotonic() - g0, "note": note}
                log(f"{name}: {note}")
                continue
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
                print(strip_queries(traceback.format_exc()), file=sys.stderr, flush=True)
            err = describe_error(e, 500)
            log(f"{name}: FAILED after {time.monotonic() - g0:.0f}s: {err}", "warning")
            report[name] = {"status": "missing", "s": time.monotonic() - g0, "error": err}
            entries[name] = {"status": "missing", "error": err}
            for layer_name in layer_names:
                entries[layer_name] = {"status": "missing", "group": name, "error": err}
            if not is_sst and carry_h.get(name, 0) > 0:
                if not old_loaded:
                    old_manifest, old_loaded = _load_manifest(store), True
                carried = carry_forward(old_manifest, at, layer_names, carry_h[name])
                if carried:
                    layers_c, origin = carried
                    entries.update(layers_c)
                    entries[name] = {"status": "carried", "carried_from": origin, "error": err}
                    report[name]["status"] = "carried"
                    report[name]["note"] = f"reused layers from the {origin} run"
                    log(f"{name}: reusing its layers from the {origin} run")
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
            values = layer.values
            if sea is not None and fill is not None:
                values = extend_to_coast(values, sea, fill, coast_cells)
            data, header = vg.encode(values, layer.enc, grid, {"layer": layer.name})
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
    if code:
        info["code"] = code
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
    missing = sum(1 for g in report.values() if g["status"] == "missing")
    carried = sum(1 for g in report.values() if g["status"] == "carried")
    parts = [f"{missing} of {len(report)} groups missing"] if missing else []
    parts += [f"{carried} reused from an earlier run"] if carried else []
    outcome = ", ".join(["published", *parts])
    _report(summarize(at, report, time.monotonic() - t0, outcome))
    return 0


def _load_manifest(store: Store) -> dict[str, Any] | None:
    try:
        data = store.get(MANIFEST_KEY)
        return json.loads(data) if data else None
    except Exception as e:  # noqa: BLE001 — only carry-forward needs it
        log(
            f"couldn't read the old manifest ({describe_error(e, 300)}); nothing to carry",
            "warning",
        )
        return None


def _note(layers: list[Layer | Vector]) -> str:
    """Source problems a group survived (e.g. SST without GOES), for the summary."""
    notes = []
    for layer in layers:
        errs = layer.meta.get("source_errors")
        if errs:
            notes += [f"{k} failed: {v}" for k, v in errs.items()]
        notes += [f"{k}: {v}" for k, v in (layer.meta.get("source_notes") or {}).items()]
        if (server := layer.meta.get("server")) and "coastwatch" not in server:
            notes.append(f"from {server}")
        found = layer.meta.get("granules_found") or {}
        notes += [f"{k} {v} granules" for k, v in found.items() if k.endswith("_failed")]
    return "; ".join(dict.fromkeys(notes))


def _report(md: str) -> None:
    print(md, flush=True)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a") as f:
            f.write(md + "\n")
