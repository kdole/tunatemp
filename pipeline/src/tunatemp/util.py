"""Logging and retry helpers shared by the run and the source fetchers."""

from __future__ import annotations

import contextlib
import os
import re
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


class NoRetry(RuntimeError):
    """A failure that retrying in this run can't fix (e.g. our IP is on a server's blacklist,
    or the host already failed every attempt earlier in the run). `with_retries` re-raises it
    at once."""


# A URL's query: after a full URL, or after urllib3's "with url: /path" (no host).
_QUERY = re.compile(
    r"""(https?://([^/\s?#:"'<>\]]+)[^\s?"'<>\]]*|with url: /[^\s?]*)\?[^\s"'<>\]]+"""
)


def strip_queries(text: str) -> str:
    """`text` with URL queries cut to `?…`, because a download redirect can be a signed URL and
    errors are published in the manifest. NOAA's stay: they're the ERDDAP request, and public."""

    def cut(m: re.Match[str]) -> str:
        host = (m.group(2) or "").lower()
        return m.group(0) if host.endswith(".noaa.gov") else f"{m.group(1)}?…"

    return _QUERY.sub(cut, text)


def describe_error(e: BaseException, limit: int = 600) -> str:
    """`Type: message`, plus the URL for HTTP client errors (httpx/requests often omit it) and
    the underlying cause when the message alone is vague (e.g. `[Errno 101] Network is
    unreachable` hiding an IPv4 timeout). Safe to publish: see `strip_queries`."""
    parts = [f"{type(e).__name__}: {e}"]
    req = None
    with contextlib.suppress(RuntimeError):  # httpx raises if the request isn't set
        req = getattr(e, "request", None)
    url = getattr(req, "url", None)
    if url is not None and str(url) not in parts[0]:
        parts.append(f"[{getattr(req, 'method', 'GET')} {url}]")
    cause = e.__cause__ or e.__context__
    if cause is not None and str(cause) and str(cause) not in parts[0]:
        parts.append(f"(cause: {type(cause).__name__}: {cause})")
    return strip_queries(" ".join(parts))[:limit]


def with_retries(fn: Callable[[], Any], attempts: int = 3, sleep=time.sleep) -> Any:
    for i in range(attempts):
        try:
            return fn()
        except NoRetry:
            raise
        except Exception as e:  # noqa: BLE001 — any source failure is retried, then reported
            if i == attempts - 1:
                raise
            wait = BACKOFF_S[min(i, len(BACKOFF_S) - 1)]
            log(f"  attempt {i + 1} failed ({describe_error(e)}); retrying in {wait}s")
            sleep(wait)
    raise AssertionError("unreachable")
