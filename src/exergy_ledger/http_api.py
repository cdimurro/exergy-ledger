"""Zero-dependency read-only HTTP API, Google Sheets CSV exporter, and static server."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from ._http_common import _CORS, MAX_REQUEST_BODY_BYTES, _json_resp
from ._http_routes import (
    _chains,
    _export_csv,
    _health,
    _optional_analytics,
    _recompute,
    _records_filtered,
    _serve_static,
    _sources,
    _verify_notation,
)
from .api_analytics import ANALYTICS_ROUTES
from .companion_routes import COMPANION_ROUTES, handle_companion_public

__all__ = [
    "MAX_REQUEST_BODY_BYTES",
    "create_http_server",
    "handle_api_request",
    "serve_http",
]


def handle_api_request(
    method: str,
    path_with_query: str,
    *,
    db_path: Path,
    web_dir: Path,
    range_header: str | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """Pure-function router for API endpoints and static web assets."""
    parsed = urlsplit(path_with_query)
    path, qs, verb = parsed.path or "/", parse_qs(parsed.query), method.upper()
    if verb == "OPTIONS" and path.startswith("/api/v1/"):
        return 204, dict(_CORS), b""
    if verb not in {"GET", "HEAD"}:
        return _json_resp(405, {"ok": False, "error": f"method {verb} not allowed"})
    try:
        if path == "/api/v1/health":
            return _health(db_path)
        if path == "/api/v1/sources":
            return _sources(db_path)
        if path == "/api/v1/records":
            rows = _records_filtered(db_path, qs, default_limit=100)
            return _json_resp(200, {"count": len(rows), "records": rows})
        if path == "/api/v1/chains":
            return _chains(db_path, qs)
        if path == "/api/v1/recompute":
            return _recompute(db_path, qs)
        if path == "/api/v1/verify-notation":
            return _verify_notation(qs)
        if path == "/api/v1/export.csv":
            return _export_csv(db_path, qs)
        if path in COMPANION_ROUTES:
            companion = handle_companion_public(path, db_path, qs)
            if companion is not None:
                return companion
        if path in ANALYTICS_ROUTES:
            return _optional_analytics(path, db_path, qs)
        if path.startswith("/api/"):
            return _json_resp(404, {"ok": False, "error": f"unknown route: {path}"})
        return _serve_static(path, web_dir, range_header=range_header)
    except ValueError as exc:
        return _json_resp(400, {"ok": False, "error": str(exc)})


def create_http_server(
    db_path: Path,
    web_dir: Path,
    host: str = "127.0.0.1",
    port: int = 8080,
) -> ThreadingHTTPServer:
    """Create a ThreadingHTTPServer bound to host:port serving the API and explorer."""
    resolved_db, resolved_web = Path(db_path), Path(web_dir)

    class _Handler(BaseHTTPRequestHandler):
        def _dispatch(self, verb: str) -> None:
            status, headers, body = handle_api_request(
                verb,
                self.path,
                db_path=resolved_db,
                web_dir=resolved_web,
                range_header=self.headers.get("Range"),
            )
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            if verb != "HEAD" and body:
                self.wfile.write(body)

        def do_GET(self) -> None:
            self._dispatch("GET")

        def do_HEAD(self) -> None:
            self._dispatch("HEAD")

        def do_OPTIONS(self) -> None:
            self._dispatch("OPTIONS")

        def log_message(self, format: str, *args: Any) -> None:
            return None

    return ThreadingHTTPServer((host, port), _Handler)


def serve_http(
    db_path: Path,
    web_dir: Path,
    host: str = "127.0.0.1",
    port: int = 8080,
) -> None:
    """Run the Exergy Ledger HTTP API and static web explorer until interrupted."""
    server = create_http_server(db_path, web_dir, host=host, port=port)
    try:
        server.serve_forever()
    finally:
        server.server_close()
