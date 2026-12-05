import gzip
import json
import threading
import urllib.request

import pytest

from tunatemp.serve import make_server


def test_serve_sends_cors_and_gzip_encoding(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({"runs": []}))
    (tmp_path / "a.grid.bin").write_bytes(gzip.compress(b"\x01\x02"))
    server = make_server(tmp_path, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/"
    try:
        with urllib.request.urlopen(base + "manifest.json") as r:
            assert r.headers["Access-Control-Allow-Origin"] == "*"
            assert r.headers["Content-Encoding"] is None
            assert json.loads(r.read()) == {"runs": []}
        with urllib.request.urlopen(base + "a.grid.bin") as r:
            assert r.headers["Content-Encoding"] == "gzip"
            assert gzip.decompress(r.read()) == b"\x01\x02"
    finally:
        server.shutdown()
        server.server_close()


def test_serve_needs_a_run_folder(tmp_path):
    with pytest.raises(FileNotFoundError, match="manifest.json"):
        make_server(tmp_path, port=0)
