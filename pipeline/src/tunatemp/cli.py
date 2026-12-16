"""Command-line entry point: `tunatemp <command>`."""

from __future__ import annotations

import argparse
import contextlib
import os
import sys
import threading
from datetime import UTC, datetime

from tunatemp.config import load_config


def parse_at(value: str | None) -> datetime:
    """The run hour: `value` (UTC unless it has an offset) or now, truncated to the hour.

    Not a future hour: it would stay the newest run, hiding the real ones, until that hour came."""
    now = datetime.now(UTC)
    if value:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
        t = t if t.tzinfo else t.replace(tzinfo=UTC)
        if t > now:
            raise ValueError(f"--at {value} is in the future (now {now:%Y-%m-%dT%H:%MZ})")
    else:
        t = now
    return t.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tunatemp")
    parser.add_argument("--config", help="path to config.yaml (default: pipeline/config.yaml)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("show-config", help="print the region and grid settings")
    run = sub.add_parser("run", help="build and publish the layers for one hour")
    run.add_argument("--at", help="run hour, UTC ISO, e.g. 2025-08-17T20 (default: this hour)")
    run.add_argument(
        "--layers", nargs="*", help="only these groups (sst chl chlpass mur currents ssh buoys)"
    )
    run.add_argument("--out", help="write to this local folder instead of R2")
    health = sub.add_parser("health", help="summarize recent runs from the published manifest")
    health.add_argument("--days", type=float, default=7, help="look back this many days (7)")
    health.add_argument("--manifest", help="manifest URL or file (default: data.tunatemp.com)")
    serve = sub.add_parser("serve", help="serve a `run --out` folder to the local web app")
    serve.add_argument("dir", help="folder written by `tunatemp run --out`")
    serve.add_argument("--port", type=int, default=8765, help="port on 127.0.0.1 (8765)")
    args = parser.parse_args(argv)

    if args.command == "serve":
        from tunatemp.serve import make_server

        try:
            server = make_server(args.dir, args.port)
        except (FileNotFoundError, OSError) as e:
            print(f"tunatemp serve: {e}", file=sys.stderr)
            return 2
        print(
            f"serving {args.dir} — open http://localhost:5173/?data=http://127.0.0.1:{args.port}/"
        )
        print("(start the app with `cd web && npm run dev`; Ctrl-C to stop)", flush=True)
        with contextlib.suppress(KeyboardInterrupt):
            server.serve_forever()
        return 0

    if args.command == "health":
        from tunatemp.health import MANIFEST_URL, format_health, load_manifest, summarize

        m = load_manifest(args.manifest or MANIFEST_URL)
        print(format_health(summarize(m, datetime.now(UTC), args.days)))
        return 0
    cfg = load_config(args.config)
    if args.command == "show-config":
        print(f"region: {cfg['region']['name']}  bbox [W,S,E,N]: {cfg.bbox.as_list()}")
        print(
            f"grid: analysis {cfg['grid']['analysis_deg']}°, display {cfg['grid']['display_deg']}°"
        )
        return 0
    if args.command == "run":
        from tunatemp.publish import LocalStore, R2Store
        from tunatemp.run import run as run_pipeline

        at = parse_at(args.at)
        store = LocalStore(args.out) if args.out else R2Store()
        rc = run_pipeline(cfg, at, store, groups=args.layers)
        if any(t.name.startswith("group-") for t in threading.enumerate()):
            # A timed-out group's thread (and any pool threads it started) can't be stopped and
            # would block interpreter exit; everything worth keeping is published by now.
            print("exiting with abandoned group threads still running", flush=True)
            sys.stdout.flush()
            os._exit(rc)
        return rc
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
