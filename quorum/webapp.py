#!/usr/bin/env python3
"""Stdlib HTTP server: JSON API + static single-page frontend.

Endpoints
---------
GET  /                       web/index.html
GET  /styles.css, /app.js    static assets
GET  /api/state              everything the four tabs need
GET  /api/research/SYM?range  chart series + indicators + levels + debate
POST /api/advance            run the next session
POST /api/run-all            reset + replay all 21 sessions
POST /api/reset              back to the opening debate (0/21)
POST /api/star               {"symbol": "V"} toggle star
POST /api/config             {"risk_level": 7, ...} hot-reloadable settings

Binds 0.0.0.0 so the sandbox preview proxy can reach it; no host/origin checks
and no frame-blocking headers.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"

from quorum.engine import Engine  # noqa: E402

_lock = threading.Lock()
_engine: Engine | None = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = Engine()
    return _engine


MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8", ".json": "application/json; charset=utf-8",
        ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon"}


class Handler(BaseHTTPRequestHandler):
    server_version = "QuorumLite/0.1"
    protocol_version = "HTTP/1.1"

    # -- helpers ------------------------------------------------------------ #
    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b"{}"
            return json.loads(raw.decode("utf-8") or "{}")
        except Exception:  # noqa: BLE001
            return {}

    def log_message(self, fmt, *args):  # concise logging
        print(f"[web] {self.address_string()} {fmt % args}", flush=True)

    # -- routes ------------------------------------------------------------- #
    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/" or path == "/index.html":
            return self._static("index.html")
        if path == "/api/state":
            with _lock:
                return self._json(200, get_engine().snapshot())
        if path.startswith("/api/research/"):
            sym = path.split("/api/research/", 1)[1].split("?")[0].upper()
            rng = parse_qs(parsed.query).get("range", ["2M"])[0]
            with _lock:
                res = get_engine().research(sym, rng)
            return self._json(200, res) if res else self._json(404, {"error": "unknown symbol"})
        if path.startswith("/api/"):
            return self._json(404, {"error": "unknown endpoint"})
        return self._static(path.lstrip("/"))

    def do_POST(self):  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        body = self._body()
        eng = get_engine()
        try:
            with _lock:
                if path == "/api/advance":
                    res = eng.advance()
                    return self._json(200, {"ok": True, "result": res, "state": eng.snapshot()})
                if path == "/api/run-all":
                    eng.reset()
                    eng.run_all()
                    return self._json(200, {"ok": True, "state": eng.snapshot()})
                if path == "/api/reset":
                    eng.reset()
                    return self._json(200, {"ok": True, "state": eng.snapshot()})
                if path == "/api/star":
                    sym = str(body.get("symbol", "")).upper()
                    return self._json(200, {"ok": True, "starred": eng.toggle_star(sym)})
                if path == "/api/config":
                    return self._json(200, {"ok": True, "config": eng.update_config(body)})
        except Exception as exc:  # noqa: BLE001
            return self._json(409, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
        return self._json(404, {"ok": False, "error": "unknown endpoint"})

    def _static(self, rel: str):
        rel = rel or "index.html"
        target = (WEB_DIR / rel).resolve()
        if not str(target).startswith(str(WEB_DIR.resolve())) or not target.is_file():
            return self._json(404, {"error": "not found"})
        ctype = MIME.get(target.suffix, "application/octet-stream")
        return self._send(200, target.read_bytes(), ctype)


def serve(port: int = 8000, host: str = "0.0.0.0") -> None:
    httpd = ThreadingHTTPServer((host, port), Handler)
    print(f"[web] Quorum-lite serving on http://{host}:{port}  (dataset: "
          f"{get_engine().snapshot()['dataset']['mode']})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="0.0.0.0")
    a = ap.parse_args()
    serve(a.port, a.host)