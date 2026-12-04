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

from .constants import SPEC_VERSION
from .models import RECORD_COLUMNS, LedgerRecord
from .notation import verify_ledger_notation
from .recompute import recompute_record_t0
from .storage import query_sqlite, read_sqlite_records
from .vocab import load_sources

_CORS: dict[str, str] = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
}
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
    return query_sqlite(
        db_path,
        geo_code=_p(qs, "geo"),
        sector_code=_p(qs, "sector"),
        stage=_p(qs, "stage"),
        carrier=_p(qs, "carrier"),
        source_id=_p(qs, "source"),
        evidence_class=_p(qs, "evidence_class"),
        include_reference=_pbool(qs, "include_reference", True),
        max_temp_c=_pfloat(qs, "max_temp_c"),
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
        ok, detail = verify_ledger_notation(notation)
    except ValueError as exc:
        return _json_resp(200, {"ok": False, "notation": notation, "detail": str(exc)})
    return _json_resp(200, {"ok": ok, "notation": notation, "detail": detail})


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
    if path == "/api/v1/resolve":
        from .resolver import resolve_temperature_state

        return _json_resp(
            200,
            resolve_temperature_state(
                energy_mwh=_pfloat(qs, "energy_mwh") or 1.0,
                carrier=_p(qs, "carrier") or "heat_unspecified",
                stream_type=_p(qs, "stream_type"),
                end_use=_p(qs, "end_use") or "process_heat",
                sector_code=_p(qs, "sector"),
                sink_c=20.0
                if _pfloat(qs, "sink_c") is None
                else float(_pfloat(qs, "sink_c")),
                source_c=_pfloat(qs, "source_c"),
                return_c=_pfloat(qs, "return_c"),
                cold_service_c=_pfloat(qs, "cold_service_c"),
                ambient_sink_c=_pfloat(qs, "ambient_sink_c"),
                setpoint_c=_pfloat(qs, "setpoint_c"),
                pressure_bar_abs=_pfloat(qs, "pressure_bar_abs"),
                pressure_bar_gauge=_pfloat(qs, "pressure_bar_g"),
                pressure_psi_g=_pfloat(qs, "pressure_psi_g"),
                nameplate_supply_c=_pfloat(qs, "nameplate_supply_c"),
                nameplate_return_c=_pfloat(qs, "nameplate_return_c"),
                nameplate_pressure_bar_g=_pfloat(qs, "nameplate_pressure_bar_g"),
                process_key=_p(qs, "process_key"),
            ),
        )

    if path == "/api/v1/electrification-wedge":
        from .scenarios import run_wedge_scenario

        scen = run_wedge_scenario(
            read_sqlite_records(db_path),
            geo_code=_p(qs, "geo"),
            sector_code=_p(qs, "sector"),
            max_temp_c=_pfloat(qs, "max_temp_c"),
        )
        limit = _pint(qs, "limit", 50)
        scen["top_opportunities"] = scen["top_opportunities"][:limit]
        return _json_resp(200, scen)

    if path == "/api/v1/blindness-index":
        from .blindness import compute_blindness_index

        recs = read_sqlite_records(db_path)
        if geo := _p(qs, "geo"):
            recs = [r for r in recs if r.geo_code == geo]
        group_by = _p(qs, "group_by") or "geo_source_carrier"
        payload = compute_blindness_index(recs, group_by=group_by)
        limit = _pint(qs, "limit", 50)
        if isinstance(payload.get("bounty_board"), list):
            payload = {**payload, "bounty_board": payload["bounty_board"][:limit]}
        return _json_resp(200, payload)

    if path == "/api/v1/storage-tiers":
        from .dynamic_t0 import screen_thermal_storage_tiers

        sink_c = _pfloat(qs, "sink_c")
        loss = _pfloat(qs, "thermal_loss_fraction")
        tiers = screen_thermal_storage_tiers(
            sink_c=20.0 if sink_c is None else sink_c,
            thermal_loss_fraction=0.05 if loss is None else loss,
        )
        return _json_resp(200, {"count": len(tiers), "tiers": tiers})

    if path == "/api/v1/benchmark":
        from .benchmark import evaluate_benchmark, load_benchmark, run_reference_solver

        bench = load_benchmark()
        preds = run_reference_solver(bench)
        return _json_resp(200, evaluate_benchmark(preds, bench))

    from .scenarios import run_symbiosis_scenario

    max_km = _pfloat(qs, "max_distance_km")
    return _json_resp(
        200,
        run_symbiosis_scenario(
            max_distance_km=15.0 if max_km is None else max_km,
            limit=_pint(qs, "limit", 25),
        ),
    )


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
        if path in {
            "/api/v1/resolve",
            "/api/v1/electrification-wedge",
            "/api/v1/blindness-index",
            "/api/v1/symbiosis",
            "/api/v1/storage-tiers",
            "/api/v1/benchmark",
        }:
            return _optional_analytics(path, db_path, qs)
        if path.startswith("/api/"):
            return _json_resp(404, {"ok": False, "error": f"unknown route: {path}"})
        return _serve_static(path, web_dir, range_header=range_header)
    except ValueError as exc:
        return _json_resp(400, {"ok": False, "error": str(exc)})


def create_http_server(
    db_path: Path, web_dir: Path, host: str = "127.0.0.1", port: int = 8080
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
    db_path: Path, web_dir: Path, host: str = "127.0.0.1", port: int = 8080
) -> None:
    """Run the Exergy Ledger HTTP API and static web explorer until interrupted."""
    server = create_http_server(db_path, web_dir, host=host, port=port)
    try:
        server.serve_forever()
    finally:
        server.server_close()
