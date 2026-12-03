"""Logging and retry helpers shared by the run and the source fetchers."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import Any

BACKOFF_S = (10, 30)


def log(msg: str, level: str = "info") -> None:
    # In GitHub Actions, warnings/errors become annotations on the run page.
    if level != "info" and os.environ.get("GITHUB_ACTIONS"):
        print(f"::{level}::{msg}", flush=True)
    else:
        print(msg if level == "info" else f"{level.upper()}: {msg}", flush=True)


def with_retries(fn: Callable[[], Any], attempts: int = 3, sleep=time.sleep) -> Any:
    for i in range(attempts):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 — any source failure is retried, then reported
            if i == attempts - 1:
                raise
            wait = BACKOFF_S[min(i, len(BACKOFF_S) - 1)]
            log(f"  attempt {i + 1} failed ({type(e).__name__}: {e}); retrying in {wait}s")
            sleep(wait)
    raise AssertionError("unreachable")
