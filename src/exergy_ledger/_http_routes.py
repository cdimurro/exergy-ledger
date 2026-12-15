"""API route handlers and static asset serving for the read-only HTTP API."""

from __future__ import annotations

import csv
import io
import mimetypes
import sqlite3
from pathlib import Path

from ._http_common import (
    _CORS,
    _json_resp,
    _p,
    _pfloat,
    _pint,
    _records_filtered,
)
from .constants import SPEC_VERSION
from .models import RECORD_COLUMNS, LedgerRecord
from .notation import parse_ledger_notation, verify_ledger_notation
from .recompute import recompute_record_t0
from .vocab import load_sources

_MIME: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".parquet": "application/octet-stream",
    ".svg": "image/svg+xml",
    ".csv": "text/csv; charset=utf-8",
}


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
