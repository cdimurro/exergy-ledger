"""Optional Model Context Protocol (MCP) server for agent-ready Exergy Ledger queries."""

from __future__ import annotations

import argparse
import os
import sqlite3
from pathlib import Path
from typing import Any, Sequence

from .chains import build_chain_views
from .constants import CANONICAL_T0_C, SPEC_VERSION
from .models import LedgerRecord
from .notation import verify_ledger_notation
from .recompute import recompute_records_t0
from .storage import query_sqlite
from .vocab import load_sources


def _mcp_server_class() -> Any:
    try:
        from mcp.server import MCPServer

        return MCPServer
    except ImportError:
        try:
            from mcp.server.fastmcp import FastMCP

            return FastMCP
        except ImportError as exc:  # pragma: no cover
            raise ImportError(
                'MCP support requires `python -m pip install "exergy-ledger[mcp]"`'
            ) from exc


def _resolve_db_path(db_path: Path | str | None = None) -> Path:
    if db_path is not None:
        return Path(db_path)
    env_path = os.environ.get("EXERGY_LEDGER_DB")
    if env_path:
        return Path(env_path)
    return Path("data/published/exergy_ledger.sqlite")


def create_mcp_server(db_path: Path | str | None = None) -> Any:
    """Create the Exergy Ledger MCP server without opening a network port."""
    server_cls = _mcp_server_class()
    target_db = _resolve_db_path(db_path)
    server = server_cls(
        "exergy-ledger",
        instructions=(
            "Query the open glocal Exergy Ledger (v0.2). Always report energy quantity "
            "and energy quality (fx, accessible_exergy_mwh, T0, and fidelity_tier) together. "
            "Keep empirical observations separate from deterministic reference calculations "
            "(data_quality_flag='reference_calculation') and preserve bounded intervals "
            "(including open-ended >1000 C bins)."
        ),
    )

    @server.tool()
    def list_sources() -> dict[str, Any]:
        """List registered open and adapter-only data sources with live DB counts."""
        sources = load_sources()
        counts: dict[str, int] = {}
        if target_db.exists():
            conn = sqlite3.connect(target_db)
            try:
                for sid, cnt in conn.execute(
                    "SELECT source_id, COUNT(*) FROM records GROUP BY source_id"
                ):
                    counts[sid] = int(cnt)
            finally:
                conn.close()
        return {
            "ok": True,
            "spec_version": SPEC_VERSION,
            "db_path": str(target_db),
            "db_available": target_db.exists(),
            "sources": [
                {**s, "db_record_count": counts.get(s["source_id"], 0)} for s in sources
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
        max_temp_c: float | None = None,
        include_reference: bool = False,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Query physical-state energy and exergy records from the SQLite ledger."""
        if not target_db.exists():
            return {"ok": False, "error": f"database not found at {target_db}"}
        rows = query_sqlite(
            target_db,
            geo_code=geo_code,
            sector_code=sector_code,
            stage=stage,
            carrier=carrier,
            source_id=source_id,
            evidence_class=evidence_class,
            include_reference=include_reference,
            max_temp_c=max_temp_c,
            limit=max(1, min(limit, 500)),
        )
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
            return {"ok": False, "error": f"database not found at {target_db}"}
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
        limit: int = 25,
    ) -> dict[str, Any]:
        """Find low/medium-temperature useful industrial heat suited for heat pumps and electrification."""
        if not target_db.exists():
            return {"ok": False, "error": f"database not found at {target_db}"}
        clauses = [
            "stage = 'useful'",
            "stream_type = 'heat'",
            "((source_c IS NOT NULL AND source_c <= ?) OR (source_c_max IS NOT NULL AND source_c_max <= ?))",
        ]
        params: list[Any] = [max_temp_c, max_temp_c]
        if geo_code:
            clauses.append("geo_code = ?")
            params.append(geo_code)
        if sector_code:
            clauses.append("sector_code = ?")
            params.append(sector_code)
        sql = (
            "SELECT geo_code, sector_code, source_label, period_start, source_c, source_c_min, "
            "source_c_max, energy_mwh, fx, fx_low, fx_high, accessible_exergy_mwh, "
            "accessible_exergy_mwh_low, accessible_exergy_mwh_high, notation, source_id "
            f"FROM v_empirical_records WHERE {' AND '.join(clauses)} "
            "ORDER BY energy_mwh DESC LIMIT ?"
        )
        params.append(max(1, min(limit, 200)))
        conn = sqlite3.connect(target_db)
        conn.row_factory = sqlite3.Row
        try:
            items = []
            for row in conn.execute(sql, params):
                d = dict(row)
                fx_upper = d["fx"] if d["fx"] is not None else d["fx_high"]
                d["carnot_cop_floor_at_upper_temp"] = (
                    round(1.0 / fx_upper, 2) if fx_upper and fx_upper > 0 else None
                )
                items.append(d)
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
            return {"ok": False, "error": f"database not found at {target_db}"}
        rows = query_sqlite(
            target_db,
            geo_code=geo_code,
            source_id=source_id,
            include_reference=include_reference,
            limit=max(1, min(limit, 200)),
        )
        before = [LedgerRecord.from_dict(r) for r in rows]
        after = recompute_records_t0(before, sink_c=sink_c)
        diffs = []
        for b, a in zip(before, after):
            diffs.append(
                {
                    "record_id": b.record_id,
                    "geo_code": b.geo_code,
                    "stage": b.stage,
                    "sink_c_before": b.sink_c,
                    "sink_c_after": a.sink_c,
                    "fx_before": b.fx,
                    "fx_after": a.fx,
                    "fx_low_before": b.fx_low,
                    "fx_low_after": a.fx_low,
                    "fx_high_before": b.fx_high,
                    "fx_high_after": a.fx_high,
                    "notation_after": a.notation,
                }
            )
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
            ok, detail = verify_ledger_notation(notation)
            return {"ok": ok, "notation": notation, "detail": detail}
        except ValueError as exc:
            return {"ok": False, "notation": notation, "error": str(exc)}

    @server.tool()
    def resolve_temperature_state(
        energy_mwh: float = 1.0,
        carrier: str = "heat_unspecified",
        stream_type: str | None = None,
        end_use: str = "process_heat",
        sector_code: str | None = None,
        sink_c: float = CANONICAL_T0_C,
        source_c: float | None = None,
        return_c: float | None = None,
        cold_service_c: float | None = None,
        ambient_sink_c: float | None = None,
        setpoint_c: float | None = None,
        pressure_bar_abs: float | None = None,
        pressure_bar_gauge: float | None = None,
        pressure_psi_g: float | None = None,
        nameplate_supply_c: float | None = None,
        nameplate_return_c: float | None = None,
        nameplate_pressure_bar_g: float | None = None,
        process_key: str | None = None,
    ) -> dict[str, Any]:
        """Resolve thermal physical state via measured temps, steam pressure->Tsat, nameplate, or cited dictionary, returning fx, plain_gloss, and single next_question."""
        from .resolver import resolve_temperature_state as _resolve

        try:
            return _resolve(
                energy_mwh=energy_mwh,
                carrier=carrier,
                stream_type=stream_type,
                end_use=end_use,
                sector_code=sector_code,
                sink_c=sink_c,
                source_c=source_c,
                return_c=return_c,
                cold_service_c=cold_service_c,
                ambient_sink_c=ambient_sink_c,
                setpoint_c=setpoint_c,
                pressure_bar_abs=pressure_bar_abs,
                pressure_bar_gauge=pressure_bar_gauge,
                pressure_psi_g=pressure_psi_g,
                nameplate_supply_c=nameplate_supply_c,
                nameplate_return_c=nameplate_return_c,
                nameplate_pressure_bar_g=nameplate_pressure_bar_g,
                process_key=process_key,
            )
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

    @server.tool()
    def analyze_exergy_wedge(
        geo_code: str | None = None,
        sector_code: str | None = None,
        max_temp_c: float | None = None,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Run the labeled Exergy Wedge electrification scenario (includes assumptions_table and sensitivity_ranges)."""
        if not target_db.exists():
            return {"ok": False, "error": f"database not found at {target_db}"}
        from .scenarios import run_wedge_scenario
        from .storage import read_sqlite_records

        recs = read_sqlite_records(target_db)
        scen = run_wedge_scenario(
            recs, geo_code=geo_code, sector_code=sector_code, max_temp_c=max_temp_c
        )
        lim = max(1, min(limit, 200))
        scen["top_opportunities"] = scen["top_opportunities"][:lim]
        return {"ok": True, **scen}

    @server.tool()
    def get_blindness_index(
        geo_code: str | None = None,
        group_by: str = "geo_source_carrier",
        top_n: int = 20,
    ) -> dict[str, Any]:
        """Return the Exergy Blindness Index (F0 share overall and per source) and top missing-state bounties."""
        if not target_db.exists():
            return {"ok": False, "error": f"database not found at {target_db}"}
        from .blindness import compute_blindness_index
        from .storage import read_sqlite_records

        recs = read_sqlite_records(target_db)
        if geo_code:
            recs = [r for r in recs if r.geo_code == geo_code]
        payload = compute_blindness_index(recs, group_by=group_by)
        lim = max(1, min(top_n, 200))
        return {
            "ok": True,
            **payload,
            "bounty_board": payload["bounty_board"][:lim],
        }

    @server.tool()
    def match_symbiosis(
        max_distance_km: float = 10.0,
        min_pinch_k: float = 10.0,
        allow_heat_pump_boost: bool = True,
        sink_c: float = CANONICAL_T0_C,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Run the labeled synthetic industrial-park waste-heat symbiosis scenario with sensitivity ranges."""
        from .scenarios import run_symbiosis_scenario

        lim = max(1, min(limit, 100))
        scen = run_symbiosis_scenario(
            max_distance_km=max_distance_km,
            min_pinch_k=min_pinch_k,
            allow_heat_pump_boost=allow_heat_pump_boost,
            sink_c=sink_c,
            limit=lim,
        )
        return {"ok": True, **scen}

    @server.tool()
    def screen_thermal_storage(
        storage_temps_c: list[float] | None = None,
        sink_c: float = CANONICAL_T0_C,
        thermal_loss_fraction: float = 0.05,
    ) -> dict[str, Any]:
        """Screen thermal storage tiers (90-1000 C) for thermal exergy factor and round-trip efficiency."""
        from .dynamic_t0 import screen_thermal_storage_tiers

        temps = storage_temps_c or [90.0, 150.0, 300.0, 600.0, 1000.0]
        tiers = screen_thermal_storage_tiers(
            temps, sink_c=sink_c, thermal_loss_fraction=thermal_loss_fraction
        )
        return {"ok": True, "sink_c": sink_c, "tiers": tiers}

    @server.tool()
    def run_exergy_benchmark() -> dict[str, Any]:
        """Run the draft 25-case internal self-consistency suite (circularity check only; pending external review and LLM runs)."""
        from .benchmark import evaluate_benchmark, load_benchmark, run_reference_solver

        bench = load_benchmark()
        preds = run_reference_solver(bench)
        return {"ok": True, **evaluate_benchmark(preds, bench)}

    return server


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="exergy-ledger-mcp", description="MCP server for Exergy Ledger."
    )
    parser.add_argument("--db", default=None, help="Path to exergy_ledger.sqlite")
    parser.add_argument(
        "--transport", choices=("stdio", "streamable-http"), default="stdio"
    )
    args = parser.parse_args(argv)
    server = create_mcp_server(db_path=args.db)
    server.run(transport=args.transport)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
