"""Zero-dependency Model Context Protocol server for agent-ready Exergy Ledger queries."""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path
from typing import Any, Sequence

try:  # monorepo / editable install: one shared zero-dependency kit
    from exergy_analyst.mcp_kit import Server, schema_for
except ImportError:  # pragma: no cover - standalone install outside the monorepo
    from ._mcp_fallback import Server, schema_for

from .chains import build_chain_views
from .constants import CANONICAL_T0_C, SPEC_VERSION
from .db_cache import ensure_published_db, resolve_db_path
from .models import LedgerRecord
from .notation import parse_ledger_notation, verify_ledger_notation
from .recompute import recompute_records_t0
from .resolver import resolve_temperature_state as _resolve_temperature
from .storage import query_sqlite
from .vocab import load_sources

INSTRUCTIONS = (
    "Query the open glocal Exergy Ledger (v0.4). Call describe_ledger first to see safe "
    "views and scopes, and use summarize_ledger or scope='global_reconciled'/'canonical_leaf' "
    "to avoid double-counting. Always report energy quantity and energy quality "
    "(fx, accessible_exergy_mwh, T0, and fidelity_tier) together, keep empirical rows "
    "separate from reference_calculation rows, and preserve bounded intervals "
    "(including open-ended >1000 C bins)."
)
_FX_FIELDS = ("fx", "fx_low", "fx_high")
_OPPORTUNITY_SQL = (
    "SELECT e.geo_code, e.sector_code, e.source_label, e.period_start, e.source_c, "
    "e.source_c_min, e.source_c_max, e.energy_mwh, e.fx, e.fx_low, e.fx_high, "
    "e.accessible_exergy_mwh, e.accessible_exergy_mwh_low, "
    "e.accessible_exergy_mwh_high, e.notation, e.source_id "
    "FROM v_empirical_records e "
    "JOIN record_scope s ON s.record_id = e.record_id "
    "WHERE {clauses} ORDER BY e.energy_mwh DESC LIMIT ?"
)


def _resolve_db_path(db_path: Path | str | None = None) -> Path:
    return resolve_db_path(db_path)


def _resolve_tool(**state: Any) -> dict[str, Any]:
    try:
        return _resolve_temperature(**state)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}


def create_mcp_server(
    db_path: Path | str | None = None, *, include_companion: bool | None = None
) -> Server:
    """Create the Exergy Ledger MCP server without opening a network port."""

    target_db = _resolve_db_path(db_path)
    server = Server("exergy-ledger", instructions=INSTRUCTIONS)

    def _missing() -> dict[str, Any]:
        return {
            "ok": False,
            "error": (
                f"database not found at {target_db}; run 'exergy-ledger download-db' "
                "or set EXERGY_LEDGER_DB"
            ),
        }

    @server.tool()
    def list_sources() -> dict[str, Any]:
        """List registered open and adapter-only data sources with live DB counts."""
        counts: dict[str, int] = {}
        if target_db.exists():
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
            "db_path": str(target_db),
            "db_available": target_db.exists(),
            "sources": [
                {**s, "db_record_count": counts.get(s["source_id"], 0)}
                for s in load_sources()
            ],
        }

    @server.tool()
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
    ) -> dict[str, Any]:
        """Query physical-state energy and exergy records from the SQLite ledger."""
        if not target_db.exists():
            return _missing()
        try:
            rows = query_sqlite(
                target_db,
                geo_code=geo_code,
                sector_code=sector_code,
                stage=stage,
                carrier=carrier,
                source_id=source_id,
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
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "count": len(rows), "records": rows}

    @server.tool()
    def get_chain_view(
        chain_id: str | None = None,
        geo_code: str | None = None,
        source_id: str | None = None,
        include_reference: bool = True,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Return interval-aware primary->applied Chain Views with second-law checks."""
        if not target_db.exists():
            return _missing()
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

    @server.tool()
    def find_electrification_opportunities(
        max_temp_c: float = 400.0,
        geo_code: str | None = None,
        sector_code: str | None = None,
        exclude_aggregates: bool = True,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Find low/medium-temperature useful industrial heat suited for heat pumps and electrification."""
        if not target_db.exists():
            return _missing()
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
                upper = record["fx"] if record["fx"] is not None else record["fx_high"]
                record["carnot_cop_floor_at_upper_temp"] = (
                    round(1.0 / upper, 2) if upper and upper > 0 else None
                )
                items.append(record)
        finally:
            conn.close()
        return {
            "ok": True,
            "max_temp_c": max_temp_c,
            "count": len(items),
            "opportunities": items,
        }

    @server.tool()
    def recompute_t0_preview(
        sink_c: float = 25.0,
        geo_code: str | None = None,
        source_id: str | None = None,
        include_reference: bool = True,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Preview dead-state T0 recomputation in memory without modifying stored files."""
        if not target_db.exists():
            return _missing()
        rows = query_sqlite(
            target_db,
            geo_code=geo_code,
            source_id=source_id,
            include_reference=include_reference,
            limit=max(1, min(limit, 200)),
        )
        before = [LedgerRecord.from_dict(r) for r in rows]
        diffs = [
            {
                "record_id": b.record_id,
                "geo_code": b.geo_code,
                "stage": b.stage,
                "sink_c_before": b.sink_c,
                "sink_c_after": a.sink_c,
                **{f"{key}_before": getattr(b, key) for key in _FX_FIELDS},
                **{f"{key}_after": getattr(a, key) for key in _FX_FIELDS},
                "notation_after": a.notation,
            }
            for b, a in zip(before, recompute_records_t0(before, sink_c=sink_c))
        ]
        return {
            "ok": True,
            "target_t0_c": sink_c,
            "canonical_t0_c": CANONICAL_T0_C,
            "count": len(diffs),
            "records": diffs,
        }

    @server.tool()
    def verify_notation(notation: str) -> dict[str, Any]:
        """Independently re-derive and verify fx or fx bounds directly from a notation string."""
        try:
            parsed = parse_ledger_notation(notation)
            ok, detail = verify_ledger_notation(notation)
            return {
                "ok": ok,
                "notation": notation,
                "detail": detail,
                "unit": parsed.unit,
                "base_unit": parsed.base_unit,
                "energy_form": parsed.energy_form,
            }
        except ValueError as exc:
            return {"ok": False, "notation": notation, "error": str(exc)}

    server.add_tool(
        "resolve_temperature_state",
        _resolve_tool,
        description=(
            "Resolve thermal physical state via measured temps, steam pressure->Tsat, "
            "nameplate, or cited dictionary, returning fx, plain_gloss, and single "
            "next_question."
        ),
        input_schema=schema_for(_resolve_temperature),
    )

    @server.tool()
    def analyze_exergy_wedge(
        geo_code: str | None = None,
        sector_code: str | None = None,
        max_temp_c: float | None = None,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Run the labeled Exergy Wedge electrification scenario with sensitivity ranges."""
        if not target_db.exists():
            return _missing()
        from .scenarios import run_wedge_scenario
        from .storage import read_sqlite_records

        scen = run_wedge_scenario(
            read_sqlite_records(target_db),
            geo_code=geo_code,
            sector_code=sector_code,
            max_temp_c=max_temp_c,
        )
        scen["top_opportunities"] = scen["top_opportunities"][: max(1, min(limit, 200))]
        return {"ok": True, **scen}

    @server.tool()
    def get_blindness_index(
        geo_code: str | None = None,
        group_by: str = "geo_source_carrier",
        top_n: int = 20,
    ) -> dict[str, Any]:
        """Return the Exergy Blindness Index and top missing-state bounties."""
        if not target_db.exists():
            return _missing()
        from .blindness import compute_blindness_index
        from .storage import read_sqlite_records

        recs = read_sqlite_records(target_db)
        if geo_code:
            recs = [r for r in recs if r.geo_code == geo_code]
        payload = compute_blindness_index(recs, group_by=group_by)
        return {
            "ok": True,
            **payload,
            "bounty_board": payload["bounty_board"][: max(1, min(top_n, 200))],
        }

    @server.tool()
    def match_symbiosis(
        max_distance_km: float = 10.0,
        min_pinch_k: float = 10.0,
        allow_heat_pump_boost: bool = True,
        sink_c: float = CANONICAL_T0_C,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Run the labeled synthetic industrial-park waste-heat symbiosis scenario."""
        from .scenarios import run_symbiosis_scenario

        scen = run_symbiosis_scenario(
            max_distance_km=max_distance_km,
            min_pinch_k=min_pinch_k,
            allow_heat_pump_boost=allow_heat_pump_boost,
            sink_c=sink_c,
            limit=max(1, min(limit, 100)),
        )
        return {"ok": True, **scen}

    @server.tool()
    def screen_thermal_storage(
        storage_temps_c: list[float] | None = None,
        sink_c: float = CANONICAL_T0_C,
        thermal_loss_fraction: float = 0.05,
    ) -> dict[str, Any]:
        """Screen thermal storage tiers (90-1000 C) for exergy factor and round-trip efficiency."""
        from .dynamic_t0 import screen_thermal_storage_tiers

        return {
            "ok": True,
            "sink_c": sink_c,
            "tiers": screen_thermal_storage_tiers(
                storage_temps_c or [90.0, 150.0, 300.0, 600.0, 1000.0],
                sink_c=sink_c,
                thermal_loss_fraction=thermal_loss_fraction,
            ),
        }

    @server.tool()
    def run_exergy_benchmark() -> dict[str, Any]:
        """Run the draft 25-case internal self-consistency suite (circularity check only)."""
        from .benchmark import evaluate_benchmark, load_benchmark, run_reference_solver

        bench = load_benchmark()
        return {"ok": True, **evaluate_benchmark(run_reference_solver(bench), bench)}

    from ._mcp_discovery import register_discovery_tools

    register_discovery_tools(server, target_db)

    from ._mcp_companion_tools import (
        has_companion_tables,
        register_companion_tools,
        register_open_domain_tools,
    )

    register_open_domain_tools(server, target_db)
    if (
        include_companion
        if include_companion is not None
        else has_companion_tables(target_db)
    ):
        register_companion_tools(server, target_db)
    return server


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="exergy-ledger-mcp", description="MCP server for Exergy Ledger."
    )
    parser.add_argument("--db", default=None, help="Path to exergy_ledger.sqlite")
    parser.add_argument(
        "--include-companion",
        action="store_true",
        help="Expose public companion price/project/accounting MCP tools.",
    )
    parser.add_argument(
        "--no-auto-download",
        action="store_true",
        help="Disable automatic download of the published SQLite database when missing.",
    )
    parsed = parser.parse_args(argv)
    resolved_db = ensure_published_db(
        parsed.db, auto_download=not parsed.no_auto_download
    )
    return create_mcp_server(
        db_path=resolved_db,
        include_companion=True if parsed.include_companion else None,
    ).run_stdio()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
