"""Command-line entry point: `tunatemp <command>`."""

from __future__ import annotations

import argparse
import sys

from tunatemp.config import load_config


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tunatemp")
    parser.add_argument("--config", help="path to config.yaml (default: pipeline/config.yaml)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("show-config", help="print the region and grid settings")
    run = sub.add_parser("run", help="run the pipeline for one timestamp (Phase 1)")
    run.add_argument("--at", help="run timestamp, UTC ISO (default: now, rounded to the hour)")
    run.add_argument("--layers", nargs="*", help="only these layers")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    if args.command == "show-config":
        print(f"region: {cfg['region']['name']}  bbox [W,S,E,N]: {cfg.bbox.as_list()}")
        print(
            f"grid: analysis {cfg['grid']['analysis_deg']}°, display {cfg['grid']['display_deg']}°"
        )
        return 0
    if args.command == "run":
        print("tunatemp run: not implemented yet (Phase 1)", file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
