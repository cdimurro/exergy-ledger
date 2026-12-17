"""Versioned JSON contracts shared by Ledger stdio and the optional MCP SDK."""

from __future__ import annotations

from pathlib import Path
from typing import Any

LEGACY_PROTOCOL = "2024-11-05"
SUPPORTED_PROTOCOLS = (LEGACY_PROTOCOL, "2025-03-26", "2025-06-18", "2025-11-25")
READ_ONLY_ANNOTATIONS: dict[str, bool] = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}


def supports_structured(protocol: str) -> bool:
    return protocol >= "2025-06-18"


def missing_database(path: Path | None) -> dict[str, Any]:
    position = f" at {path}" if path is not None else ""
    return {
        "ok": False,
        "error_code": "database_unavailable",
        "error": (
            f"Ledger database unavailable{position}; run 'exergy-ledger download-db' "
            "and restart, or set EXERGY_LEDGER_DB to your own SQLite file."
        ),
    }


def _object(**fields: Any) -> dict[str, Any]:
    def to_schema(field: Any) -> dict[str, Any]:
        if isinstance(field, dict):
            return field
        if field == "objects":
            return {"type": "array", "items": {"type": "object"}}
        return {"type": field}

    return {
        "type": "object",
        "required": ["ok", *fields],
        "properties": {
            "ok": {"type": "boolean"},
            **{name: to_schema(field) for name, field in fields.items()},
        },
    }


_DB = {
    "database_status": {"enum": ["verified_release", "caller_supplied", "unavailable"]},
    "dataset_version": {"type": ["string", "null"]},
}
_OPPORTUNITIES = {
    "type": "array",
    "items": {
        "type": "object",
        "required": [
            "carnot_heating_cop_ceiling_at_upper_temp",
            "carnot_hot_reservoir_c",
            "carnot_cold_reservoir_c",
        ],
        "properties": {
            key: {"type": ["number", "null"]}
            for key in (
                "carnot_heating_cop_ceiling_at_upper_temp",
                "carnot_hot_reservoir_c",
                "carnot_cold_reservoir_c",
            )
        },
    },
}

OUTPUT_SCHEMAS = {
    "list_sources": _object(db_available="boolean", sources="objects", **_DB),
    "query_ledger": _object(count="integer", records="objects"),
    "get_chain_view": _object(count="integer", chains="objects"),
    "find_electrification_opportunities": _object(
        max_temp_c="number",
        count="integer",
        opportunities=_OPPORTUNITIES,
        carnot_heating_cop_basis="string",
    ),
    "recompute_t0_preview": _object(
        target_t0_c="number", count="integer", records="objects"
    ),
    "verify_notation": _object(notation="string", detail="string"),
    "resolve_temperature_state": _object(resolution_method="string"),
    "analyze_exergy_wedge": _object(top_opportunities="objects"),
    "get_blindness_index": _object(bounty_board="objects"),
    "match_symbiosis": _object(match_count="integer", matches="objects"),
    "screen_thermal_storage": _object(sink_c="number", tiers="objects"),
    "run_exergy_benchmark": _object(
        passed="integer", total="integer", suite_status="string"
    ),
    "describe_ledger": _object(totals="object", catalog="objects", **_DB),
    "summarize_ledger": _object(count="integer", groups="objects"),
    "query_material_circularity": _object(streams="objects", matches="objects"),
    "query_biosphere_restoration": _object(
        stocks="objects", restoration="objects", benchmarks="objects"
    ),
    "query_exergy_mismatch": _object(count="integer", rows="objects"),
    "evaluate_accounting_case": _object(),
    "query_companion_prices": _object(count="integer", rows="objects"),
    "query_companion_projects": _object(count="integer", rows="objects"),
    "query_service_benchmarks": _object(services="objects", equipment="objects"),
    "convert_energy_units": _object(status="string"),
}
