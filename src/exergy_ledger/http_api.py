"""Zero-dependency read-only HTTP API, Google Sheets CSV exporter, and static server."""

from __future__ import annotations

import csv
import io
import json
import mimetypes
import sqlite3
from dataclasses import asdict, is_dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .api_analytics import ANALYTICS_ROUTES
from .companion_routes import COMPANION_ROUTES, handle_companion_public
from .constants import SPEC_VERSION
from .models import RECORD_COLUMNS, LedgerRecord
from .notation import parse_ledger_notation, verify_ledger_notation
from .recompute import recompute_record_t0
from .storage import query_sqlite
from .vocab import load_sources

_CORS: dict[str, str] = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
}
# A request body is bounded before it is read into memory.
MAX_REQUEST_BODY_BYTES = 1024 * 1024
_MIME: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".parquet": "application/octet-stream",
    ".svg": "image/svg+xml",
    ".csv": "text/csv; charset=utf-8",
}


def _json_resp(
    status: int, payload: Any, *, cors: bool = True
) -> tuple[int, dict[str, str], bytes]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    hdrs = {
        "Content-Type": "application/json; charset=utf-8",
        "Content-Length": str(len(body)),
    }
    if cors:
        hdrs.update(_CORS)
    return status, hdrs, body


def _p(qs: dict[str, list[str]], key: str) -> str | None:
    vals = qs.get(key)
    return vals[0].strip() if vals and vals[0].strip() else None


def _pint(
    qs: dict[str, list[str]], key: str, default: int, *, maximum: int = 5000
) -> int:
    raw = _p(qs, key)
    return default if raw is None else max(1, min(maximum, int(raw)))


def _pfloat(qs: dict[str, list[str]], key: str) -> float | None:
    raw = _p(qs, key)
    return float(raw) if raw is not None else None


def _pbool(qs: dict[str, list[str]], key: str, default: bool) -> bool:
    raw = _p(qs, key)
    return default if raw is None else raw.lower() in {"1", "true", "yes", "y"}


def _serialize(obj: Any) -> Any:
    if hasattr(obj, "to_dict"):
        return obj.to_dict()
    if is_dataclass(obj) and not isinstance(obj, type):
        return asdict(obj)
    return obj


def _records_filtered(
    db_path: Path, qs: dict[str, list[str]], *, default_limit: int = 100
) -> list[dict[str, Any]]:
    year_raw = _p(qs, "year")
    return query_sqlite(
        db_path,
        geo_code=_p(qs, "geo"),
        sector_code=_p(qs, "sector"),
        stage=_p(qs, "stage"),
        carrier=_p(qs, "carrier"),
        source_id=_p(qs, "source"),
        evidence_class=_p(qs, "evidence_class"),
        fidelity_tier=_p(qs, "fidelity_tier"),
        stream_type=_p(qs, "stream_type"),
        year=int(year_raw) if year_raw is not None else None,
        scope=_p(qs, "scope"),
        include_reference=_pbool(qs, "include_reference", True),
        min_temp_c=_pfloat(qs, "min_temp_c"),
        max_temp_c=_pfloat(qs, "max_temp_c"),
        canonical_only=_pbool(qs, "canonical_only", False),
        global_reconciled_only=_pbool(qs, "global_reconciled_only", False),
        limit=_pint(qs, "limit", default_limit),
    )


def _health(db_path: Path) -> tuple[int, dict[str, str], bytes]:
    avail, count = db_path.exists(), 0
    if avail:
        conn = sqlite3.connect(db_path)
        try:
            count = int(conn.execute("SELECT COUNT(*) FROM records").fetchone()[0])
        finally:
            conn.close()
    return _json_resp(
        200,
        {
            "ok": True,
            "spec_version": SPEC_VERSION,
            "db_available": avail,
            "record_count": count,
        },
    )


def _sources(db_path: Path) -> tuple[int, dict[str, str], bytes]:
    counts: dict[str, int] = {}
    if db_path.exists():
        conn = sqlite3.connect(db_path)
        try:
            counts = {
                str(s): int(c)
                for s, c in conn.execute(
                    "SELECT source_id, COUNT(*) FROM records GROUP BY source_id"
                )
            }
        finally:
            conn.close()
    items = [
        {**e, "record_count": counts.get(e["source_id"], 0)} for e in load_sources()
    ]
    return _json_resp(200, {"count": len(items), "sources": items})


def _chains(
    db_path: Path, qs: dict[str, list[str]]
) -> tuple[int, dict[str, str], bytes]:
    clauses, params = ["1=1"], []
    for key, col in (
        ("chain_id", "chain_id"),
        ("geo", "geo_code"),
        ("source", "source_id"),
    ):
        if val := _p(qs, key):
            clauses.append(f"{col} = ?")
            params.append(val)
    params.append(_pint(qs, "limit", 50))
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            f"SELECT * FROM chains WHERE {' AND '.join(clauses)} ORDER BY geo_code, chain_id LIMIT ?",
            params,
        ).fetchall()
    finally:
        conn.close()
    chains = [
        {
            k: (bool(v) if k.endswith("has_open_upper") else v)
            for k, v in dict(r).items()
        }
        for r in rows
    ]
    return _json_resp(200, {"count": len(chains), "chains": chains})


def _recompute(
    db_path: Path, qs: dict[str, list[str]]
) -> tuple[int, dict[str, str], bytes]:
    sink_c = _pfloat(qs, "sink_c")
    sink_c = 25.0 if sink_c is None else sink_c
    recomp, skipped = [], []
    for row in _records_filtered(db_path, qs, default_limit=50):
        rec = LedgerRecord.from_dict(row)
        try:
            recomp.append(recompute_record_t0(rec, sink_c=sink_c).to_dict())
        except ValueError as exc:
            skipped.append({"record_id": rec.record_id, "reason": str(exc)})
    return _json_resp(
        200,
        {"sink_c": sink_c, "count": len(recomp), "records": recomp, "skipped": skipped},
    )


def _verify_notation(qs: dict[str, list[str]]) -> tuple[int, dict[str, str], bytes]:
    notation = _p(qs, "notation")
    if not notation:
        return _json_resp(
            400, {"ok": False, "error": "missing required query parameter: notation"}
        )
    try:
        parsed = parse_ledger_notation(notation)
        ok, detail = verify_ledger_notation(notation)
    except ValueError as exc:
        return _json_resp(200, {"ok": False, "notation": notation, "detail": str(exc)})
    return _json_resp(
        200,
        {
            "ok": ok,
            "notation": notation,
            "detail": detail,
            "unit": parsed.unit,
            "base_unit": parsed.base_unit,
            "energy_form": parsed.energy_form,
        },
    )


def _export_csv(
    db_path: Path, qs: dict[str, list[str]]
) -> tuple[int, dict[str, str], bytes]:
    rows = _records_filtered(db_path, qs, default_limit=500)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=RECORD_COLUMNS)
    writer.writeheader()
    for row in rows:
        writer.writerow({c: row.get(c) for c in RECORD_COLUMNS})
    body = buf.getvalue().encode("utf-8")
    hdrs = {
        "Content-Type": "text/csv; charset=utf-8",
        "Content-Length": str(len(body)),
        "Content-Disposition": 'inline; filename="exergy_ledger_export.csv"',
        **_CORS,
    }
    return 200, hdrs, body


def _optional_analytics(
    path: str, db_path: Path, qs: dict[str, list[str]]
) -> tuple[int, dict[str, str], bytes]:
    from .api_analytics import run_analytics

    return _json_resp(200, run_analytics(path, db_path, qs))


def _serve_static(
    path: str, web_dir: Path, range_header: str | None = None
) -> tuple[int, dict[str, str], bytes]:
    rel = "index.html" if path in {"", "/"} else path.lstrip("/")
    root = web_dir.resolve()
    target = (root / rel).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        return _json_resp(403, {"ok": False, "error": "forbidden"}, cors=False)
    if not target.is_file():
        return _json_resp(404, {"ok": False, "error": "not found"}, cors=False)

    data = target.read_bytes()
    ctype = (
        _MIME.get(target.suffix.lower())
        or mimetypes.guess_type(str(target))[0]
        or "application/octet-stream"
    )
    total = len(data)
    if range_header and range_header.startswith("bytes="):
        start_s, _, end_s = (
            range_header.removeprefix("bytes=").split(",")[0].strip().partition("-")
        )
        try:
            start = int(start_s) if start_s else max(0, total - int(end_s))
            end = int(end_s) if (start_s and end_s) else total - 1
            if 0 <= start <= end < total:
                chunk = data[start : end + 1]
                return (
                    206,
                    {
                        "Content-Type": ctype,
                        "Content-Length": str(len(chunk)),
                        "Accept-Ranges": "bytes",
                        "Content-Range": f"bytes {start}-{end}/{total}",
                        **_CORS,
                    },
                    chunk,
                )
        except ValueError:
            pass
    return (
        200,
        {
            "Content-Type": ctype,
            "Content-Length": str(total),
            "Accept-Ranges": "bytes",
            **_CORS,
        },
        data,
    )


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
