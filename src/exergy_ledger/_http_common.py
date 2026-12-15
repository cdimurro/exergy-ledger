"""Shared response, query-parameter, and record-filtering helpers for the HTTP API."""

from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from .storage import query_sqlite

_CORS: dict[str, str] = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
}
# A request body is bounded before it is read into memory.
MAX_REQUEST_BODY_BYTES = 1024 * 1024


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
