"""MCP source, record, chain, and industrial-heat discovery tools."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from ._mcp_contract import READ_ONLY_ANNOTATIONS, missing_database
from .chains import build_chain_views
from .constants import KELVIN_OFFSET, SPEC_VERSION
from .models import LedgerRecord
from .storage import query_sqlite
from .vocab import load_sources

CARNOT_HEATING_COP_BASIS = (
    "Reversible heating COP ceiling Th/(Th - Tc) for two isothermal reservoirs "
    "with temperatures on the Kelvin scale. Th is the stated useful-heat point "
    "or closed upper temperature; Tc is the record's reference T0 (sink_c). "
    "Not a lower bound, actual heat-source temperature, or equipment COP estimate. "
    "Withheld when the upper temperature is open or a positive lift cannot be established."
)
_OPPORTUNITY_SQL = (
    "SELECT e.geo_code, e.sector_code, e.source_label, e.period_start, e.source_c, "
    "e.source_c_min, e.source_c_max, e.energy_mwh, e.fx, e.fx_low, e.fx_high, e.fx_high_open, e.sink_c, "
    "e.accessible_exergy_mwh, e.accessible_exergy_mwh_low, "
    "e.accessible_exergy_mwh_high, e.notation, e.source_id "
    "FROM v_empirical_records e "
    "JOIN record_scope s ON s.record_id = e.record_id "
    "WHERE {clauses} ORDER BY e.energy_mwh DESC LIMIT ?"
)


def register_data_tools(
    server: Any, target_db: Path | None, provenance: dict[str, Any]
) -> None:
    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    def list_sources() -> dict[str, Any]:
        """List registered open and adapter-only data sources with live DB counts."""
        counts: dict[str, int] = {}
        if target_db is not None and target_db.exists():
            conn = sqlite3.connect(target_db)
            try:
                counts = {
                    sid: int(cnt)
                    for sid, cnt in conn.execute(
                        "SELECT source_id, COUNT(*) FROM records GROUP BY source_id"
                    )
                }
            finally:
                conn.close()
        return {
            "ok": True,
            "spec_version": SPEC_VERSION,
            "db_path": str(target_db) if target_db is not None else None,
            "db_available": target_db is not None and target_db.exists(),
            **provenance,
            "sources": [
                {**s, "db_record_count": counts.get(s["source_id"], 0)}
                for s in load_sources()
            ],
        }

    @server.tool(
        annotations=READ_ONLY_ANNOTATIONS,
        description=(
            "Query physical-state energy and exergy records from the SQLite ledger. "
            "Look up a single row by its exact record_id. "
            "Use source_id to filter by dataset, not by record. "
            "All supplied filters apply together; unknown physical values remain null."
        ),
    )
    def query_ledger(
        geo_code: str | None = None,
        sector_code: str | None = None,
        stage: str | None = None,
        carrier: str | None = None,
        source_id: str | None = None,
        evidence_class: str | None = None,
        fidelity_tier: str | None = None,
        stream_type: str | None = None,
        year: int | None = None,
        scope: str | None = None,
        min_temp_c: float | None = None,
        max_temp_c: float | None = None,
        include_reference: bool = False,
        limit: int = 25,
        *,
        record_id: str | None = None,
    ) -> dict[str, Any]:
        """Query physical-state energy and exergy records from the SQLite ledger."""
        if target_db is None or not target_db.exists():
            return missing_database(target_db)
        try:
            rows = query_sqlite(
                target_db,
                geo_code=geo_code,
                sector_code=sector_code,
                stage=stage,
                carrier=carrier,
                source_id=source_id,
                record_id=record_id,
                evidence_class=evidence_class,
                fidelity_tier=fidelity_tier,
                stream_type=stream_type,
                year=year,
                scope=scope,
                include_reference=include_reference,
                min_temp_c=min_temp_c,
                max_temp_c=max_temp_c,
                limit=max(1, min(limit, 500)),
            )
        except ValueError as exc:
            return {"ok": False, "error": str(exc), "error_code": "invalid_arguments"}
        return {"ok": True, "count": len(rows), "records": rows}

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    def get_chain_view(
        chain_id: str | None = None,
        geo_code: str | None = None,
        source_id: str | None = None,
        include_reference: bool = True,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Return interval-aware primary->applied Chain Views with second-law checks."""
        if target_db is None or not target_db.exists():
            return missing_database(target_db)
        rows = query_sqlite(
            target_db,
            geo_code=geo_code,
            source_id=source_id,
            include_reference=include_reference,
            limit=5000,
        )
        recs = [LedgerRecord.from_dict(r) for r in rows]
        if chain_id:
            recs = [r for r in recs if r.chain_id == chain_id]
        chains = [c.to_flat_dict() for c in build_chain_views(recs)][
            : max(1, min(limit, 200))
        ]
        return {"ok": True, "count": len(chains), "chains": chains}

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    def find_electrification_opportunities(
        max_temp_c: float = 400.0,
        geo_code: str | None = None,
        sector_code: str | None = None,
        exclude_aggregates: bool = True,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Screen useful heat using the reversible heating COP ceiling for its stated reservoirs, not expected equipment COP."""
        if target_db is None or not target_db.exists():
            return missing_database(target_db)
        clauses = [
            "e.stage = 'useful'",
            "e.stream_type = 'heat'",
            "((e.source_c IS NOT NULL AND e.source_c <= ?) OR "
            "(e.source_c_max IS NOT NULL AND e.source_c_max <= ?))",
        ]
        params: list[Any] = [max_temp_c, max_temp_c]
        if exclude_aggregates and not geo_code:
            clauses.append("s.is_geo_aggregate = 0")
        if geo_code:
            clauses.append("e.geo_code = ?")
            params.append(geo_code)
        if sector_code:
            clauses.append("e.sector_code = ?")
            params.append(sector_code)
        params.append(max(1, min(limit, 200)))
        conn = sqlite3.connect(target_db)
        conn.row_factory = sqlite3.Row
        try:
            items = []
            for row in conn.execute(
                _OPPORTUNITY_SQL.format(clauses=" AND ".join(clauses)), params
            ):
                record = dict(row)
                hot_c = (
                    None
                    if record["fx_high_open"]
                    else (
                        record["source_c_max"]
                        if record["source_c_max"] is not None
                        else record["source_c"]
                    )
                )
                cold_c = record["sink_c"]
                ceiling = None
                if (
                    hot_c is not None
                    and cold_c is not None
                    and hot_c > cold_c > -KELVIN_OFFSET
                ):
                    ceiling = round((hot_c + KELVIN_OFFSET) / (hot_c - cold_c), 2)
                record.update(
                    carnot_heating_cop_ceiling_at_upper_temp=ceiling,
                    carnot_hot_reservoir_c=hot_c,
                    carnot_cold_reservoir_c=cold_c,
                )
                items.append(record)
        finally:
            conn.close()
        return {
            "ok": True,
            "max_temp_c": max_temp_c,
            "count": len(items),
            "opportunities": items,
            "carnot_heating_cop_basis": CARNOT_HEATING_COP_BASIS,
        }
