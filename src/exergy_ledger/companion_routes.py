"""Public read-only companion endpoints for API v1."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Mapping

from .companion_storage import query_companion_table

CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
}
COMPANION_ROUTES = {
    "/api/v1/prices": "price_snapshots",
    "/api/v1/services": "service_benchmarks",
    "/api/v1/equipment": "equipment_points",
    "/api/v1/projects-public": "project_costs",
    "/api/v1/materials": "material_streams",
    "/api/v1/circularity-matches": "waste_feedstock_matches",
    "/api/v1/biosphere": "biosphere_stocks",
    "/api/v1/restoration": "restoration_benchmarks",
}
EXERGY_MISMATCH_ROUTE = "/api/v1/exergy-mismatch"
_MISMATCH_SQL = """
SELECT record_id, geo_code, sector_code, source_id, stage, carrier, source_c,
       demand_fx, implied_source_fx, energy_mwh, exergy_destroyed_mwh,
       entropy_generated_mj_per_k, matching_efficiency, fidelity_tier, notation
FROM v_exergy_mismatch
WHERE demand_fx <= ?
ORDER BY exergy_destroyed_mwh DESC
LIMIT ?
"""


def _json(status: int, payload: Any) -> tuple[int, dict[str, str], bytes]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return status, {"Content-Type": "application/json; charset=utf-8", **CORS}, body


def _table_present(db_path: Path, table: str) -> bool:
    if not db_path.exists():
        return False
    conn = sqlite3.connect(db_path)
    try:
        return (
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            is not None
        )
    finally:
        conn.close()


def _exergy_mismatch(
    db_path: Path, qs: Mapping[str, list[str]]
) -> tuple[int, dict[str, str], bytes]:
    """Serve the exergy-mismatch view, or an empty payload when it is absent."""
    values = qs.get("max_fx")
    max_fx = float(values[0]) if values and values[0].strip() else 0.45
    limit_values = qs.get("limit")
    limit = max(1, min(200, int(limit_values[0]))) if limit_values else 50
    if not db_path.exists():
        return _json(200, {"count": 0, "items": []})
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        items = [
            dict(r) for r in conn.execute(_MISMATCH_SQL, (max_fx, limit)).fetchall()
        ]
    except sqlite3.OperationalError:
        items = []
    finally:
        conn.close()
    return _json(200, {"count": len(items), "items": items})


def handle_companion_public(
    path: str, db_path: Path, qs: Mapping[str, list[str]]
) -> tuple[int, dict[str, str], bytes] | None:
    """Serve one public companion table, or an empty payload when it is absent."""
    if path == EXERGY_MISMATCH_ROUTE:
        return _exergy_mismatch(Path(db_path), qs)
    table = COMPANION_ROUTES.get(path)
    if table is None:
        return None

    def first(key: str) -> str | None:
        values = qs.get(key)
        return values[0].strip() if values and values[0].strip() else None

    if not _table_present(Path(db_path), table):
        return _json(200, {"count": 0, "items": []})
    items = query_companion_table(
        Path(db_path),
        table,
        geo_code=first("geo"),
        carrier=first("carrier"),
        source_id=first("source"),
        public_only=True,
        limit=100,
    )
    return _json(200, {"count": len(items), "items": items})
