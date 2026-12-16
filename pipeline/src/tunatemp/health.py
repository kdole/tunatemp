"""`tunatemp health`: how the hourly runs have gone, read from the published `manifest.json`.

Per group: how often it was ok (downloaded) / reused (daily product, next day not due) / carried
(failed, kept an earlier run's layers) / missing, its time,
and its longest run of consecutive bad hours (how long outages last). Also hours with no
published run, which servers delivered, and the errors behind each problem, grouped.
"""

from __future__ import annotations

import json
import re
import statistics
import urllib.request
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

MANIFEST_URL = "https://data.tunatemp.com/manifest.json"
USER_AGENT = "tunatemp-health (+https://tunatemp.com)"  # data.tunatemp.com blocks urllib's default
BAD = ("carried", "missing")


def parse_t(t: str) -> datetime:
    """Run label "2026-12-05T02Z" (or any ISO time) → aware UTC datetime."""
    s = t.replace("Z", "+00:00")
    if re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d\+00:00", s):
        s = s.replace("+00:00", ":00+00:00")
    return datetime.fromisoformat(s).astimezone(UTC)


def load_manifest(src: str = MANIFEST_URL) -> dict[str, Any]:
    if src.startswith(("http://", "https://")):
        req = urllib.request.Request(src, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    with open(src) as f:
        return json.load(f)


def group_status(run: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """{group: {"status", "s"?}}: from `info` when the run has it, else from the layer entries."""
    info = run.get("info") or {}
    if info.get("groups"):
        return {g: dict(v) for g, v in info["groups"].items()}
    out: dict[str, dict[str, Any]] = {}
    for name, e in (run.get("layers") or {}).items():
        g = e.get("group") or (name if e.get("status") == "missing" and "error" in e else None)
        if not g:
            continue
        st = (
            "missing"
            if e.get("status") == "missing"
            else "carried"
            if e.get("carried_from")
            else "ok"
        )
        prev = out.get(g, {}).get("status", "ok")
        rank = {"ok": 0, "carried": 1, "missing": 2}
        out[g] = {"status": st if rank[st] > rank[prev] else prev}
    return out


_REASONS = [
    (r"feed stalled: newest hour \S+ is (\d+) h", r"feed stalled (newest \1 h old)"),
    (r"Currently unknown datasetID", "dataset unknown (reloading)"),
    (r"blacklist", "IP blacklisted"),
    (r"time limit|timed out|[Tt]imeout", "timeout"),
    (r"unreachable|[Cc]onnect(ion)? (error|refused|failed)|ConnectError", "unreachable"),
    (r"\b([45]\d\d)\b", r"HTTP \1"),
]


def short_reason(err: str | None) -> str:
    """A long error string → "coastwatch: dataset unknown (reloading) | upwell: …"."""
    if not err:
        return "?"
    parts = []
    for p in err.split(" | "):
        p = re.sub(r"^(NoRetry: |[A-Za-z]+Error: )+", "", p.strip())
        host = ""
        m = re.match(r"([a-z0-9.-]+\.[a-z]{2,}): ", p)
        if m:
            host, p = m.group(1).split(".")[0], p[m.end() :]
        why = next(
            (m.expand(label) for pat, label in _REASONS if (m := re.search(pat, p))),
            p[:60],
        )
        parts.append(f"{host}: {why}" if host else why)
    return " | ".join(parts)


def servers(run: dict[str, Any]) -> dict[str, str]:
    """{group: server short name} for groups downloaded fresh this run (carried layers skipped)."""
    out: dict[str, str] = {}
    for e in (run.get("layers") or {}).values():
        g = e.get("group")
        if not g or e.get("status") != "ok" or e.get("carried_from") or g in out:
            continue
        via = ((e.get("fetch") or {}).get("goes18") or {}).get("via")
        if via:
            out[g] = via
        elif isinstance(e.get("server"), str):
            out[g] = server_name(e["server"])
    return out


def server_name(url: str) -> str:
    """Short label for a server URL: the host's first label, except NDBC's `dods` host."""
    host = urlparse(url).hostname or url
    return "ndbc" if host.endswith("ndbc.noaa.gov") else host.split(".")[0]


@dataclass
class GroupStats:
    counts: Counter = field(default_factory=Counter)
    seconds: list[float] = field(default_factory=list)
    longest_bad_h: int = 0
    servers: Counter = field(default_factory=Counter)


@dataclass
class Health:
    start: datetime
    end: datetime
    runs: int
    no_run_hours: list[datetime]
    durations: list[float]
    delays_min: list[float]  # published − run hour
    groups: dict[str, GroupStats]
    problems: list[tuple[str, str, int, str, str]]  # group, reason, count, first t, last t


def summarize(manifest: dict[str, Any], now: datetime, days: float) -> Health:
    end = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(days=days)
    runs = sorted(
        (r for r in manifest.get("runs", []) if start < parse_t(r["t"]) <= end),
        key=lambda r: r["t"],
    )
    have = {parse_t(r["t"]) for r in runs}
    first = min(have) if have else end
    # Hours since the first run in the window with nothing published (the current hour's run may
    # still be in flight, so it isn't counted).
    no_run, h = [], first
    while h < end:
        if h not in have:
            no_run.append(h)
        h += timedelta(hours=1)

    groups: dict[str, GroupStats] = defaultdict(GroupStats)
    streak: dict[str, int] = defaultdict(int)
    last_t: dict[str, datetime] = {}
    problems: dict[tuple[str, str], list[str]] = defaultdict(list)
    durations, delays = [], []
    for r in runs:
        t = parse_t(r["t"])
        info = r.get("info") or {}
        if "duration_s" in info:
            durations.append(float(info["duration_s"]))
        if r.get("published"):
            delays.append((parse_t(r["published"]) - t).total_seconds() / 60)
        srv = servers(r)
        for g, v in group_status(r).items():
            gs = groups[g]
            st = v.get("status", "?")
            gs.counts[st] += 1
            if "s" in v and st != "reused":
                gs.seconds.append(float(v["s"]))
            if g in srv and st != "reused":
                gs.servers[srv[g]] += 1
            # A missing hour (no run) breaks a streak: we can't say what the group would have done.
            contiguous = last_t.get(g) == t - timedelta(hours=1)
            streak[g] = (streak[g] + 1 if contiguous else 1) if st in BAD else 0
            gs.longest_bad_h = max(gs.longest_bad_h, streak[g])
            last_t[g] = t
            if st in BAD:
                err = (r.get("layers") or {}).get(g, {}).get("error")
                problems[(g, f"{st}: {short_reason(err)}")].append(r["t"])
    plist = sorted(
        ((g, why, len(ts), ts[0], ts[-1]) for (g, why), ts in problems.items()),
        key=lambda p: (-p[2], p[0]),
    )
    return Health(start, end, len(runs), no_run, durations, delays, dict(groups), plist)


def _q(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def _hm(t: datetime) -> str:
    return f"{t:%m-%d %H}Z"


def _hours(ts: list[datetime]) -> str:
    """Consecutive hours collapsed: "12-04 18Z, 12-05 03Z–05Z"."""
    out: list[str] = []
    i = 0
    while i < len(ts):
        j = i
        while j + 1 < len(ts) and ts[j + 1] - ts[j] == timedelta(hours=1):
            j += 1
        out.append(_hm(ts[i]) + (f"–{ts[j]:%HZ}" if j > i else ""))
        i = j + 1
    return ", ".join(out)


def format_health(h: Health) -> str:
    lines = [f"Runs {_hm(h.start)} – {_hm(h.end)}: {h.runs} published"]
    if h.no_run_hours:
        lines.append(
            f"Hours with no published run ({len(h.no_run_hours)}): {_hours(h.no_run_hours)}"
        )
    if h.durations:
        lines.append(
            f"Run time: median {statistics.median(h.durations):.0f} s, "
            f"p90 {_q(h.durations, 0.9):.0f} s, max {max(h.durations):.0f} s "
            f"({len(h.durations)} runs with timings)"
        )
    if h.delays_min:
        lines.append(
            f"Published after the hour: median {statistics.median(h.delays_min):.0f} min, "
            f"max {max(h.delays_min):.0f} min"
        )
    lines += [
        "",
        f"{'group':10}{'ok':>5}{'reused':>8}{'carried':>9}{'missing':>9}{'med s':>8}{'max s':>7}  "
        "longest bad streak · servers",
    ]
    for g, s in sorted(h.groups.items()):
        med = f"{statistics.median(s.seconds):.0f}" if s.seconds else "-"
        mx = f"{max(s.seconds):.0f}" if s.seconds else "-"
        srv = ", ".join(f"{k} {n}" for k, n in s.servers.most_common())
        lines.append(
            f"{g:10}{s.counts['ok']:>5}{s.counts['reused']:>8}{s.counts['carried']:>9}{s.counts['missing']:>9}"
            f"{med:>8}{mx:>7}  {s.longest_bad_h} h · {srv or '-'}"
        )
    if h.problems:
        lines += ["", "Problems (count, first – last run):"]
        for g, why, n, t0, t1 in h.problems:
            span = t0 if t0 == t1 else f"{t0} – {t1}"
            lines.append(f"  {g:9} {n:>3}×  {why}  ({span})")
    return "\n".join(lines)
