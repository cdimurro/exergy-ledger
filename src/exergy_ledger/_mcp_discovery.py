"""Agent-oriented discovery and server-side aggregation helpers for the MCP server."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from ._mcp_contract import READ_ONLY_ANNOTATIONS, missing_database
from .constants import CANONICAL_T0_C, SPEC_VERSION

VALID_SCOPES: dict[str, str] = {
    "global_reconciled": "s.is_global_reconciled = 1",
    "canonical_leaf": "s.is_canonical_leaf = 1",
    "macro_balances": (
        "s.scope_level IN ('regional_aggregate', 'national_balance', "
        "'subnational_balance', 'sector_thermal')"
    ),
    "facility_audit": "s.scope_level = 'facility_audit'",
    "sector_thermal": "s.scope_level = 'sector_thermal'",
    "reference": "s.scope_level = 'reference'",
    "all": "1=1",
}

VALID_GROUP_BY: dict[str, str] = {
    "source_id": "r.source_id",
    "geo_code": "r.geo_code",
    "sector_code": "r.sector_code",
    "carrier": "r.carrier",
    "stage": "r.stage",
    "fidelity_tier": "r.fidelity_tier",
    "stream_type": "r.stream_type",
    "scope_level": "s.scope_level",
    "reporting_year": "s.reporting_year",
}


def describe_ledger_db(db_path: Path | None) -> dict[str, Any]:
    """Return a compact, self-describing navigation map of the SQLite ledger."""
    if db_path is None or not db_path.exists():
        return missing_database(db_path)

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        total_records = int(conn.execute("SELECT COUNT(*) FROM records").fetchone()[0])
        total_chains = int(conn.execute("SELECT COUNT(*) FROM chains").fetchone()[0])
        multi_stage_chains = int(
            conn.execute(
                "SELECT COUNT(*) FROM chains WHERE stage_count >= 2"
            ).fetchone()[0]
        )
        ok_chains = int(
            conn.execute(
                "SELECT COUNT(*) FROM chains WHERE second_law_check = 'OK'"
            ).fetchone()[0]
        )
        by_scope = [
            dict(row)
            for row in conn.execute(
                """
                SELECT s.scope_level, COUNT(*) AS record_count,
                       SUM(s.is_canonical_leaf) AS canonical_leaf_count,
                       SUM(s.is_global_reconciled) AS global_reconciled_count,
                       ROUND(SUM(COALESCE(r.energy_mwh, 0.0)) / 1e6, 2) AS energy_twh
                FROM records r
                JOIN record_scope s ON s.record_id = r.record_id
                GROUP BY s.scope_level
                ORDER BY record_count DESC
                """
            )
        ]
        by_fidelity = [
            dict(row)
            for row in conn.execute(
                """
                SELECT fidelity_tier, COUNT(*) AS record_count,
                       ROUND(SUM(COALESCE(energy_mwh, 0.0)) / 1e6, 2) AS energy_twh
                FROM records
                GROUP BY fidelity_tier
                ORDER BY fidelity_tier
                """
            )
        ]
        sources = [dict(row) for row in conn.execute("SELECT * FROM v_source_summary")]
        catalog = [dict(row) for row in conn.execute("SELECT * FROM v_ledger_catalog")]
    finally:
        conn.close()

    for entry in catalog:
        if (
            entry["object_name"] == "v_industrial_heat_bands"
            and "COP floor" in entry["description"]
        ):
            entry["description"] = (
                "Leaf industrial heat by temperature band. The historical "
                "carnot_cop_floor_upper column is a stored reciprocal exergy factor, "
                "not a minimum COP; use find_electrification_opportunities for the "
                "reversible heating COP ceiling at stated reservoirs."
            )

    return {
        "ok": True,
        "spec_version": SPEC_VERSION,
        "canonical_t0_c": CANONICAL_T0_C,
        "db_path": str(db_path),
        "db_size_mb": round(db_path.stat().st_size / (1024 * 1024), 2),
        "totals": {
            "records": total_records,
            "chains": total_chains,
            "multi_stage_chains": multi_stage_chains,
            "verified_second_law_chains": ok_chains,
        },
        "anti_double_counting_rules": [
            "Never sum raw records directly; use scope='global_reconciled' (or v_global_reconciled) for global/cross-country final energy.",
            "Use scope='canonical_leaf' (or v_canonical_leaf) for single-source rollups without geo/sector/year overlap.",
            "Use v_industrial_heat_bands or find_electrification_opportunities(exclude_aggregates=True) for industrial process heat.",
            "Keep empirical rows separate from reference_calculation rows (geo_code='REF').",
        ],
        "by_scope_level": by_scope,
        "by_fidelity_tier": by_fidelity,
        "sources": sources,
        "catalog": catalog,
    }


def summarize_ledger_db(
    db_path: Path | None,
    *,
    group_by: str = "source_id",
    scope: str = "global_reconciled",
    geo_code: str | None = None,
    source_id: str | None = None,
    stage: str | None = None,
    carrier: str | None = None,
    fidelity_tier: str | None = None,
    year: int | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Run a safe, parameterized server-side aggregation over the SQLite ledger."""
    if db_path is None or not db_path.exists():
        return missing_database(db_path)
    if group_by not in VALID_GROUP_BY:
        return {
            "ok": False,
            "error_code": "invalid_arguments",
            "error": f"invalid group_by {group_by!r}; choose from {sorted(VALID_GROUP_BY)}",
        }
    if scope not in VALID_SCOPES:
        return {
            "ok": False,
            "error_code": "invalid_arguments",
            "error": f"invalid scope {scope!r}; choose from {sorted(VALID_SCOPES)}",
        }

    group_col = VALID_GROUP_BY[group_by]
    clauses = [VALID_SCOPES[scope]]
    params: list[Any] = []
    if geo_code:
        clauses.append("r.geo_code = ?")
        params.append(geo_code)
    if source_id:
        clauses.append("r.source_id = ?")
        params.append(source_id)
    if stage:
        clauses.append("r.stage = ?")
        params.append(stage)
    if carrier:
        clauses.append("r.carrier = ?")
        params.append(carrier)
    if fidelity_tier:
        clauses.append("r.fidelity_tier = ?")
        params.append(fidelity_tier)
    if year is not None:
        clauses.append("s.reporting_year = ?")
        params.append(int(year))

    lim = max(1, min(int(limit), 500))
    params.append(lim)
    sql = f"""
        SELECT
            {group_col} AS group_key,
            COUNT(*) AS record_count,
            ROUND(SUM(COALESCE(r.energy_mwh, 0.0)), 3) AS energy_mwh,
            ROUND(SUM(COALESCE(r.energy_mwh, 0.0)) / 1e6, 4) AS energy_twh,
            ROUND(
                SUM(COALESCE(r.accessible_exergy_mwh, r.accessible_exergy_mwh_low, 0.0)) / 1e6,
                4
            ) AS known_exergy_twh,
            ROUND(
                SUM(CASE WHEN r.fidelity_tier = 'F0' THEN COALESCE(r.energy_mwh, 0.0) ELSE 0.0 END) / 1e6,
                4
            ) AS f0_blind_twh,
            CASE
                WHEN SUM(COALESCE(r.energy_mwh, 0.0)) > 0
                THEN ROUND(
                    100.0 * SUM(CASE WHEN r.fidelity_tier = 'F0' THEN COALESCE(r.energy_mwh, 0.0) ELSE 0.0 END)
                    / SUM(COALESCE(r.energy_mwh, 0.0)),
                    2
                )
                ELSE 0.0
            END AS f0_blind_pct
        FROM records r
        JOIN record_scope s ON s.record_id = r.record_id
        WHERE {" AND ".join(clauses)}
        GROUP BY {group_col}
        ORDER BY energy_mwh DESC
        LIMIT ?
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        groups = [dict(row) for row in conn.execute(sql, params)]
    finally:
        conn.close()

    return {
        "ok": True,
        "scope": scope,
        "group_by": group_by,
        "count": len(groups),
        "groups": groups,
    }


def register_discovery_tools(
    server: Any, target_db: Path | None, provenance: dict[str, Any]
) -> None:
    """Register describe_ledger and summarize_ledger MCP tools on server."""

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    def describe_ledger() -> dict[str, Any]:
        """Return a complete navigation map of tables, safe SQL views, sources, scopes, and fidelity counts."""
        return {**describe_ledger_db(target_db), **provenance}

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    def summarize_ledger(
        group_by: str = "source_id",
        scope: str = "global_reconciled",
        geo_code: str | None = None,
        source_id: str | None = None,
        stage: str | None = None,
        carrier: str | None = None,
        fidelity_tier: str | None = None,
        year: int | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Aggregate energy, known exergy, and F0 blindness server-side without double-counting."""
        return summarize_ledger_db(
            target_db,
            group_by=group_by,
            scope=scope,
            geo_code=geo_code,
            source_id=source_id,
            stage=stage,
            carrier=carrier,
            fidelity_tier=fidelity_tier,
            year=year,
            limit=limit,
        )
