"""Write a run's files to a store (R2 or a local folder), then update `manifest.json` last.

Key layout (ARCHITECTURE §R2 key layout):
    manifest.json
    latest.json  (the manifest with only the newest run, ADR-037)
    runs/<T>/<published>/<layer>.grid.bin | .grid.json
`<T>` is the run's data hour (e.g. 2026-12-03T15Z); `<published>` is when it was uploaded. A
re-run of the same hour gets a fresh folder, so run files can be cached as immutable, and the
manifest entry for `<T>` is replaced. R2's lifecycle rule deletes `runs/` after 30 days; the
manifest drops runs published more than `retention_days - 1` days ago so it never points at
deleted files.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

MANIFEST_KEY = "manifest.json"
# The manifest with only the newest run (~10 KB vs ~2 MB): the app opens on it and fetches the
# full list after the first layer is drawn (ADR-037).
LATEST_KEY = "latest.json"
MANIFEST_SCHEMA = 1
CACHE_RUN = "public, max-age=31536000, immutable"
CACHE_MANIFEST = "public, max-age=60"


class Store(Protocol):
    def put(
        self,
        key: str,
        data: bytes,
        content_type: str,
        cache_control: str,
        content_encoding: str | None = None,
    ) -> None: ...

    def get(self, key: str) -> bytes | None: ...

    def list(self, prefix: str) -> list[str]: ...

    def delete(self, keys: list[str]) -> None: ...

    def describe(self) -> str: ...


class LocalStore:
    """A folder standing in for the bucket (tests, dry runs). Bytes are stored as uploaded."""

    def __init__(self, root: str | Path):
        self.root = Path(root)

    def put(self, key, data, content_type, cache_control, content_encoding=None) -> None:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)

    def get(self, key: str) -> bytes | None:
        path = self.root / key
        return path.read_bytes() if path.exists() else None

    def list(self, prefix: str) -> list[str]:
        base = self.root / prefix
        folder = base if prefix.endswith("/") else base.parent
        if not folder.exists():
            return []
        keys = (p.relative_to(self.root).as_posix() for p in folder.rglob("*") if p.is_file())
        return sorted(k for k in keys if k.startswith(prefix) and not k.endswith(".tmp"))

    def delete(self, keys: list[str]) -> None:
        for k in keys:
            (self.root / k).unlink(missing_ok=True)

    def describe(self) -> str:
        return str(self.root)


class R2Store:
    """Cloudflare R2 through its S3 API. Credentials from the R2_* environment variables."""

    def __init__(self, env: dict[str, str] | None = None):
        import boto3

        env = dict(os.environ if env is None else env)
        missing = [
            k
            for k in ("R2_ACCOUNT_ID", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")
            if not env.get(k)
        ]
        if missing:
            raise RuntimeError(f"missing environment variables: {', '.join(missing)}")
        self.bucket = env["R2_BUCKET"]
        self.client = boto3.client(
            "s3",
            endpoint_url=f"https://{env['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",
            aws_access_key_id=env["R2_ACCESS_KEY_ID"],
            aws_secret_access_key=env["R2_SECRET_ACCESS_KEY"],
            region_name="auto",
        )

    def put(self, key, data, content_type, cache_control, content_encoding=None) -> None:
        extra = {"ContentEncoding": content_encoding} if content_encoding else {}
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
            CacheControl=cache_control,
            **extra,
        )

    def get(self, key: str) -> bytes | None:
        try:
            return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except self.client.exceptions.NoSuchKey:
            return None

    def list(self, prefix: str) -> list[str]:
        keys: list[str] = []
        for page in self.client.get_paginator("list_objects_v2").paginate(
            Bucket=self.bucket, Prefix=prefix
        ):
            keys += [o["Key"] for o in page.get("Contents", [])]
        return keys

    def delete(self, keys: list[str]) -> None:
        for i in range(0, len(keys), 1000):  # S3 DeleteObjects limit
            self.client.delete_objects(
                Bucket=self.bucket,
                Delete={"Objects": [{"Key": k} for k in keys[i : i + 1000]], "Quiet": True},
            )

    def describe(self) -> str:
        return f"r2://{self.bucket}"


def run_label(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%HZ")


def run_prefix(at: datetime, published: datetime) -> str:
    return f"runs/{run_label(at)}/{published.astimezone(UTC):%Y%m%dT%H%M%SZ}/"


def _iso(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(t: str) -> datetime:
    return datetime.fromisoformat(t.replace("Z", "+00:00"))


def _uploaded(key: str) -> datetime | None:
    """When a run file was uploaded, from its key (`runs/<T>/<published>/<name>`)."""
    try:
        return datetime.strptime(key.split("/")[2], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    except (IndexError, ValueError):
        return None


def _drop_expired(run: dict[str, Any], cutoff: datetime) -> dict[str, Any]:
    layers = dict(run.get("layers") or {})
    for name, e in layers.items():
        up = _uploaded(e.get("grid") or e.get("geojson") or "")
        if up is not None and up < cutoff:
            gone = {"status": "missing", "error": "its files have expired"}
            layers[name] = {**gone, **({"group": e["group"]} if "group" in e else {})}
    return {**run, "layers": layers}


def update_manifest(
    old: dict[str, Any] | None,
    run: dict[str, Any],
    region: dict[str, Any],
    now: datetime,
    retention_days: int,
) -> dict[str, Any]:
    """Pure: add `run` (replacing any run with the same `t`), drop expired runs, newest first.
    A kept run can use an older run's files (carried or reused layers): those that have expired
    are marked missing."""
    runs = [r for r in (old or {}).get("runs", []) if r.get("t") != run["t"]]
    runs.append(run)
    cutoff = now - timedelta(days=retention_days - 1)
    runs = [_drop_expired(r, cutoff) for r in runs if _parse(r["published"]) >= cutoff]
    runs.sort(key=lambda r: r["t"], reverse=True)
    return {
        "schema": MANIFEST_SCHEMA,
        "generated": _iso(now),
        "region": region,
        "latest": runs[0]["t"] if runs else None,
        "runs": runs,
    }


def publish_run(
    store: Store,
    at: datetime,
    files: dict[str, tuple[bytes, str, str | None]],
    layers: dict[str, dict[str, Any]],
    region: dict[str, Any],
    retention_days: int,
    now: datetime | None = None,
    info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Upload `files` (name → (bytes, content type, content encoding)) under a new run folder,
    then rewrite the manifest. `layers` entries may refer to files as `{prefix}name`. `info`
    (timings, CI run link) is stored on the run entry for debugging."""
    now = now or datetime.now(UTC)
    prefix = run_prefix(at, now)
    for name, (data, ctype, cenc) in files.items():
        store.put(prefix + name, data, ctype, CACHE_RUN, cenc)
    resolved = json.loads(json.dumps(layers).replace("{prefix}", prefix))
    run = {"t": run_label(at), "published": _iso(now), "prefix": prefix, "layers": resolved}
    if info:
        run["info"] = info
    old_bytes = store.get(MANIFEST_KEY)
    old = json.loads(old_bytes) if old_bytes else None
    manifest = update_manifest(old, run, region, now, retention_days)
    body = json.dumps(manifest, separators=(",", ":")).encode()
    store.put(MANIFEST_KEY, body, "application/json", CACHE_MANIFEST)
    latest = json.dumps({**manifest, "runs": manifest["runs"][:1]}, separators=(",", ":")).encode()
    store.put(LATEST_KEY, latest, "application/json", CACHE_MANIFEST)
    return manifest
