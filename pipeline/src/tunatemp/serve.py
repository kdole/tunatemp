"""`tunatemp serve <dir>`: serve a local run folder (`tunatemp run --out <dir>`) to the web app.

Sends what R2 sends and a plain static server doesn't: `Access-Control-Allow-Origin: *` and
`Content-Encoding: gzip` on the pre-compressed grids and GeoJSON (the app expects the browser to
inflate them). Open the dev app with `?data=http://127.0.0.1:<port>/`.
"""

from __future__ import annotations

import functools
import http.server
from pathlib import Path

GZIP_MAGIC = b"\x1f\x8b"


class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")  # re-runs into the same folder show up
        path = Path(self.translate_path(self.path))
        if path.is_file():
            with path.open("rb") as f:
                if f.read(2) == GZIP_MAGIC:
                    self.send_header("Content-Encoding", "gzip")
        super().end_headers()

    def log_message(self, format: str, *args) -> None:  # noqa: A002 — stdlib signature
        pass


def make_server(directory: str | Path, port: int = 8765) -> http.server.ThreadingHTTPServer:
    d = Path(directory).resolve()
    if not (d / "manifest.json").is_file():
        raise FileNotFoundError(f"{d} has no manifest.json (make one with `tunatemp run --out`)")
    handler = functools.partial(Handler, directory=str(d))
    return http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
