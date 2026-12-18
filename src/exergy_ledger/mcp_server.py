"""Zero-dependency Model Context Protocol server for agent-ready Exergy Ledger queries."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Sequence

from . import __version__
from ._mcp_contract import OUTPUT_SCHEMAS, READ_ONLY_ANNOTATIONS, missing_database
from ._mcp_data_tools import register_data_tools
from ._mcp_fallback import Server, make_mcp_server, schema_for
from .constants import CANONICAL_T0_C
from .db_cache import (
    DEFAULT_DATASET_VERSION,
    PublishedDatabaseError,
    caller_db_path,
    ensure_published_db,
)
from .models import LedgerRecord
from .notation import parse_ledger_notation, verify_ledger_notation
from .recompute import recompute_records_t0
from .resolver import resolve_temperature_state as _resolve_temperature
from .storage import query_sqlite

INSTRUCTIONS = (
    "Query the open glocal Exergy Ledger (v0.4). Call describe_ledger first to see safe "
    "views and scopes, and use summarize_ledger or scope='global_reconciled'/'canonical_leaf' "
    "to avoid double-counting. Always report energy quantity and energy quality "
    "(fx, accessible_exergy_mwh, T0, and fidelity_tier) together, keep empirical rows "
    "separate from reference_calculation rows, and preserve bounded intervals "
    "(including open-ended >1000 C bins)."
)
_FX_FIELDS = ("fx", "fx_low", "fx_high")


def _resolve_tool(**state: Any) -> dict[str, Any]:
    try:
        return _resolve_temperature(**state)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}


def create_mcp_server(
    db_path: Path | str | None = None,
    *,
    include_companion: bool | None = None,
    auto_download: bool = False,
    use_sdk: bool = True,
) -> Server:
    """Create a Ledger MCP server; pass use_sdk=False for fast zero-dependency stdio/vMCP."""

    target_db = caller_db_path(db_path)
    dataset_version = None
    status = "caller_supplied" if target_db is not None else "unavailable"
    if target_db is None:
        try:
            candidate = ensure_published_db(auto_download=auto_download)
        except PublishedDatabaseError as exc:
            print(
                f"exergy-ledger: published database unavailable ({exc})",
                file=sys.stderr,
            )
        else:
            if candidate.exists():
                target_db = candidate
                status = "verified_release"
                dataset_version = f"v{DEFAULT_DATASET_VERSION}"
    provenance = {"database_status": status, "dataset_version": dataset_version}
    server = make_mcp_server(
        "exergy-ledger",
        version=__version__,
        instructions=INSTRUCTIONS,
        output_schemas=OUTPUT_SCHEMAS,
        use_sdk=use_sdk,
    )
    register_data_tools(server, target_db, provenance)

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    def recompute_t0_preview(
        sink_c: float = 25.0,
        geo_code: str | None = None,
        source_id: str | None = None,
        include_reference: bool = True,
        limit: int = 20,
        climate_profile: str | None = None,
    ) -> dict[str, Any]:
        """Preview dead-state T0 recomputation (or 4-season climate_profile sweep) in memory."""
        if target_db is None or not target_db.exists():
            return missing_database(target_db)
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
        payload: dict[str, Any] = {
            "ok": True,
            "target_t0_c": sink_c,
            "canonical_t0_c": CANONICAL_T0_C,
            "count": len(diffs),
            "records": diffs,
        }
        if climate_profile is not None:
            from ._seasonal_t0 import evaluate_seasonal_t0_sweep

            payload["seasonal_sweep"] = evaluate_seasonal_t0_sweep(
                before, climate_profile=climate_profile
            )
        return payload

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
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
        annotations=READ_ONLY_ANNOTATIONS,
    )

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    def analyze_exergy_wedge(
        geo_code: str | None = None,
        sector_code: str | None = None,
        max_temp_c: float | None = None,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Run the labeled Exergy Wedge electrification scenario with sensitivity ranges."""
        if target_db is None or not target_db.exists():
            return missing_database(target_db)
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

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    def get_blindness_index(
        geo_code: str | None = None,
        group_by: str = "geo_source_carrier",
        top_n: int = 20,
    ) -> dict[str, Any]:
        """Return the Exergy Blindness Index and top missing-state bounties."""
        if target_db is None or not target_db.exists():
            return missing_database(target_db)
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

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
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

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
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

    @server.tool(annotations=READ_ONLY_ANNOTATIONS)
    def run_exergy_benchmark() -> dict[str, Any]:
        """Run the draft 25-case internal self-consistency suite (circularity check only)."""
        from .benchmark import evaluate_benchmark, load_benchmark, run_reference_solver

        bench = load_benchmark()
        return {"ok": True, **evaluate_benchmark(run_reference_solver(bench), bench)}

    from ._mcp_discovery import register_discovery_tools

    register_discovery_tools(server, target_db, provenance)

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
    return create_mcp_server(
        db_path=parsed.db,
        auto_download=not parsed.no_auto_download,
        include_companion=True if parsed.include_companion else None,
        use_sdk=False,
    ).run_stdio()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
