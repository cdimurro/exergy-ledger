"""Exergy Ledger: open glocal physical-state energy-quality database."""

from __future__ import annotations

import importlib
from typing import Any

from .constants import (
    CANONICAL_T0_C as CANONICAL_T0_C,
)
from .constants import (
    CHEMICAL_REF_C as CHEMICAL_REF_C,
)
from .constants import (
    SPEC_VERSION as SPEC_VERSION,
)

__version__ = "0.5.1"

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "break_even_input_price": (".accounting", "break_even_input_price"),
    "compare_service_compatibility": (".accounting", "compare_service_compatibility"),
    "compute_fuel_to_service_cost": (".accounting", "compute_fuel_to_service_cost"),
    "evaluate_replacement_decision": (".accounting", "evaluate_replacement_decision"),
    "evaluate_stranded_heat_pricing": (".accounting", "evaluate_stranded_heat_pricing"),
    "evaluate_benchmark": (".benchmark", "evaluate_benchmark"),
    "load_benchmark": (".benchmark", "load_benchmark"),
    "run_reference_solver": (".benchmark", "run_reference_solver"),
    "compute_blindness_index": (".blindness", "compute_blindness_index"),
    "render_blindness_markdown": (".blindness", "render_blindness_markdown"),
    "validate_state_pack": (".blindness", "validate_state_pack"),
    "generate_audit_roadmap": (".bridges", "generate_audit_roadmap"),
    "import_energy_star_csv": (".bridges", "import_energy_star_csv"),
    "import_ghg_protocol_csv": (".bridges", "import_ghg_protocol_csv"),
    "import_iso50001_audit_csv": (".bridges", "import_iso50001_audit_csv"),
    "render_audit_roadmap_markdown": (".bridges", "render_audit_roadmap_markdown"),
    "ChainSummary": (".chains", "ChainSummary"),
    "StageAggregate": (".chains", "StageAggregate"),
    "build_chain_views": (".chains", "build_chain_views"),
    "build_companion_snapshot": (".companion_export", "build_companion_snapshot"),
    "export_companion_bundle": (".companion_export", "export_companion_bundle"),
    "EquipmentPointRecord": (".companion_models", "EquipmentPointRecord"),
    "PriceSnapshotRecord": (".companion_models", "PriceSnapshotRecord"),
    "ProjectCostRecord": (".companion_models", "ProjectCostRecord"),
    "ServiceBenchmarkRecord": (".companion_models", "ServiceBenchmarkRecord"),
    "filter_public_companion": (".companion_models", "filter_public_companion"),
    "export_companion_csv": (".companion_storage", "export_companion_csv"),
    "query_companion_table": (".companion_storage", "query_companion_table"),
    "write_companion_tables": (".companion_storage", "write_companion_tables"),
    "normalize_method_id": (".constants", "normalize_method_id"),
    "to_mwh": (".constants", "to_mwh"),
    "WeatherPoint": (".dynamic_t0", "WeatherPoint"),
    "evaluate_dynamic_thermal_profile": (
        ".dynamic_t0",
        "evaluate_dynamic_thermal_profile",
    ),
    "fetch_open_meteo_hourly": (".dynamic_t0", "fetch_open_meteo_hourly"),
    "load_weather_csv": (".dynamic_t0", "load_weather_csv"),
    "screen_thermal_storage_tiers": (".dynamic_t0", "screen_thermal_storage_tiers"),
    "ElectrificationOpportunity": (".electrification", "ElectrificationOpportunity"),
    "analyze_electrification_wedge": (
        ".electrification",
        "analyze_electrification_wedge",
    ),
    "classify_thermal_tier": (".electrification", "classify_thermal_tier"),
    "extract_grid_intensity_map": (".electrification", "extract_grid_intensity_map"),
    "summarize_wedge_by_group": (".electrification", "summarize_wedge_by_group"),
    "export_excel_v02": (".excel_export", "export_excel_v02"),
    "create_http_server": (".http_api", "create_http_server"),
    "handle_api_request": (".http_api", "handle_api_request"),
    "serve_http": (".http_api", "serve_http"),
    "RECORD_COLUMNS": (".models", "RECORD_COLUMNS"),
    "LedgerRecord": (".models", "LedgerRecord"),
    "ValidationIssue": (".models", "ValidationIssue"),
    "ValidationReport": (".models", "ValidationReport"),
    "ParsedLedgerNotation": (".notation", "ParsedLedgerNotation"),
    "classify_energy_unit": (".notation", "classify_energy_unit"),
    "explain_distinguishability": (".notation", "explain_distinguishability"),
    "format_notation": (".notation", "format_notation"),
    "format_plain_gloss": (".notation", "format_plain_gloss"),
    "parse_ledger_notation": (".notation", "parse_ledger_notation"),
    "verify_ledger_notation": (".notation", "verify_ledger_notation"),
    "BuildResult": (".pipeline", "BuildResult"),
    "PipelineConfig": (".pipeline", "PipelineConfig"),
    "run_build": (".pipeline", "run_build"),
    "blackbody_radiation_exergy_factor_c": (
        ".quality",
        "blackbody_radiation_exergy_factor_c",
    ),
    "carnot_exergy_factor_c": (".quality", "carnot_exergy_factor_c"),
    "compute_quality": (".quality", "compute_quality"),
    "cooling_exergy_factor_c": (".quality", "cooling_exergy_factor_c"),
    "fuel_lookup_exergy_factor": (".quality", "fuel_lookup_exergy_factor"),
    "petela_solar_exergy_factor_c": (".quality", "petela_solar_exergy_factor_c"),
    "sensible_logmean_exergy_factor_c": (
        ".quality",
        "sensible_logmean_exergy_factor_c",
    ),
    "recompute_record_t0": (".recompute", "recompute_record_t0"),
    "recompute_records_t0": (".recompute", "recompute_records_t0"),
    "build_eu_industrial_heat_summary": (
        ".reports",
        "build_eu_industrial_heat_summary",
    ),
    "load_temperature_dictionary": (".resolver", "load_temperature_dictionary"),
    "lookup_temperature_dictionary": (".resolver", "lookup_temperature_dictionary"),
    "resolve_temperature_state": (".resolver", "resolve_temperature_state"),
    "steam_saturation_c_from_pressure": (
        ".resolver",
        "steam_saturation_c_from_pressure",
    ),
    "run_symbiosis_scenario": (".scenarios", "run_symbiosis_scenario"),
    "run_wedge_scenario": (".scenarios", "run_wedge_scenario"),
    "query_sqlite": (".storage", "query_sqlite"),
    "read_csv": (".storage", "read_csv"),
    "read_jsonl": (".storage", "read_jsonl"),
    "read_parquet": (".storage", "read_parquet"),
    "read_sqlite_records": (".storage", "read_sqlite_records"),
    "write_csv": (".storage", "write_csv"),
    "write_jsonl": (".storage", "write_jsonl"),
    "write_parquet": (".storage", "write_parquet"),
    "write_sqlite": (".storage", "write_sqlite"),
    "SymbiosisMatch": (".symbiosis", "SymbiosisMatch"),
    "ThermalAsset": (".symbiosis", "ThermalAsset"),
    "haversine_km": (".symbiosis", "haversine_km"),
    "load_assets_csv": (".symbiosis", "load_assets_csv"),
    "match_waste_heat_symbiosis": (".symbiosis", "match_waste_heat_symbiosis"),
    "reference_symbiosis_assets": (".symbiosis", "reference_symbiosis_assets"),
    "convert_energy_unit": (".units_adapter", "convert_energy_unit"),
    "filter_public_release": (".validation", "filter_public_release"),
    "validate_records": (".validation", "validate_records"),
    "load_record_schema": (".vocab", "load_record_schema"),
    "load_sources": (".vocab", "load_sources"),
    "load_vocab": (".vocab", "load_vocab"),
    "export_web_bundle": (".web_export", "export_web_bundle"),
    "build_wedge_summary_payload": (".wedge_report", "build_wedge_summary_payload"),
    "render_wedge_markdown": (".wedge_report", "render_wedge_markdown"),
    "write_wedge_brief": (".wedge_report", "write_wedge_brief"),
    "CLIMATE_PROFILES": ("._seasonal_t0", "CLIMATE_PROFILES"),
    "evaluate_seasonal_t0_sweep": ("._seasonal_t0", "evaluate_seasonal_t0_sweep"),
    "list_reference_domain_benchmarks": (
        "._seasonal_t0",
        "list_reference_domain_benchmarks",
    ),
    "load_plant_overlay_records": (".plant_overlay", "load_plant_overlay_records"),
    "summarize_plant_overlay": (".plant_overlay", "summarize_plant_overlay"),
}

__all__ = sorted(
    ["CANONICAL_T0_C", "CHEMICAL_REF_C", "SPEC_VERSION", "__version__", *_LAZY_EXPORTS]
)


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module 'exergy_ledger' has no attribute {name!r}")
    mod_name, attr_name = target
    mod = importlib.import_module(mod_name, __name__)
    val = getattr(mod, attr_name)
    globals()[name] = val
    return val


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
