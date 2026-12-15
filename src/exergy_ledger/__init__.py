"""Exergy Ledger: open glocal physical-state energy-quality database."""

from __future__ import annotations

from .accounting import (
    break_even_input_price,
    compare_service_compatibility,
    compute_fuel_to_service_cost,
    evaluate_replacement_decision,
    evaluate_stranded_heat_pricing,
)
from .benchmark import evaluate_benchmark, load_benchmark, run_reference_solver
from .blindness import (
    compute_blindness_index,
    render_blindness_markdown,
    validate_state_pack,
)
from .bridges import (
    generate_audit_roadmap,
    import_energy_star_csv,
    import_ghg_protocol_csv,
    import_iso50001_audit_csv,
    render_audit_roadmap_markdown,
)
from .chains import ChainSummary, StageAggregate, build_chain_views
from .companion_export import build_companion_snapshot, export_companion_bundle
from .companion_models import (
    EquipmentPointRecord,
    PriceSnapshotRecord,
    ProjectCostRecord,
    ServiceBenchmarkRecord,
    filter_public_companion,
)
from .companion_storage import (
    export_companion_csv,
    query_companion_table,
    write_companion_tables,
)
from .constants import (
    CANONICAL_T0_C,
    CHEMICAL_REF_C,
    SPEC_VERSION,
    normalize_method_id,
    to_mwh,
)
from .dynamic_t0 import (
    WeatherPoint,
    evaluate_dynamic_thermal_profile,
    fetch_open_meteo_hourly,
    load_weather_csv,
    screen_thermal_storage_tiers,
)
from .electrification import (
    ElectrificationOpportunity,
    analyze_electrification_wedge,
    classify_thermal_tier,
    extract_grid_intensity_map,
    summarize_wedge_by_group,
)
from .excel_export import export_excel_v02
from .http_api import create_http_server, handle_api_request, serve_http
from .models import RECORD_COLUMNS, LedgerRecord, ValidationIssue, ValidationReport
from .notation import (
    ParsedLedgerNotation,
    classify_energy_unit,
    explain_distinguishability,
    format_notation,
    format_plain_gloss,
    parse_ledger_notation,
    verify_ledger_notation,
)
from .pipeline import BuildResult, PipelineConfig, run_build
from .quality import (
    blackbody_radiation_exergy_factor_c,
    carnot_exergy_factor_c,
    compute_quality,
    cooling_exergy_factor_c,
    fuel_lookup_exergy_factor,
    petela_solar_exergy_factor_c,
    sensible_logmean_exergy_factor_c,
)
from .recompute import recompute_record_t0, recompute_records_t0
from .reports import build_eu_industrial_heat_summary
from .resolver import (
    load_temperature_dictionary,
    lookup_temperature_dictionary,
    resolve_temperature_state,
    steam_saturation_c_from_pressure,
)
from .scenarios import run_symbiosis_scenario, run_wedge_scenario
from .storage import (
    query_sqlite,
    read_csv,
    read_jsonl,
    read_parquet,
    read_sqlite_records,
    write_csv,
    write_jsonl,
    write_parquet,
    write_sqlite,
)
from .symbiosis import (
    SymbiosisMatch,
    ThermalAsset,
    haversine_km,
    load_assets_csv,
    match_waste_heat_symbiosis,
    reference_symbiosis_assets,
)
from .units_adapter import convert_energy_unit
from .validation import filter_public_release, validate_records
from .vocab import load_record_schema, load_sources, load_vocab
from .web_export import export_web_bundle
from .wedge_report import (
    build_wedge_summary_payload,
    render_wedge_markdown,
    write_wedge_brief,
)

__version__ = "0.4.5rc1"

__all__ = [
    "BuildResult",
    "CANONICAL_T0_C",
    "CHEMICAL_REF_C",
    "ChainSummary",
    "ElectrificationOpportunity",
    "EquipmentPointRecord",
    "LedgerRecord",
    "ParsedLedgerNotation",
    "classify_energy_unit",
    "PipelineConfig",
    "PriceSnapshotRecord",
    "ProjectCostRecord",
    "RECORD_COLUMNS",
    "SPEC_VERSION",
    "ServiceBenchmarkRecord",
    "StageAggregate",
    "SymbiosisMatch",
    "ThermalAsset",
    "ValidationIssue",
    "ValidationReport",
    "WeatherPoint",
    "__version__",
    "analyze_electrification_wedge",
    "blackbody_radiation_exergy_factor_c",
    "break_even_input_price",
    "build_chain_views",
    "build_companion_snapshot",
    "build_eu_industrial_heat_summary",
    "build_wedge_summary_payload",
    "carnot_exergy_factor_c",
    "classify_thermal_tier",
    "compare_service_compatibility",
    "compute_blindness_index",
    "compute_fuel_to_service_cost",
    "compute_quality",
    "convert_energy_unit",
    "cooling_exergy_factor_c",
    "create_http_server",
    "evaluate_benchmark",
    "evaluate_dynamic_thermal_profile",
    "evaluate_replacement_decision",
    "evaluate_stranded_heat_pricing",
    "explain_distinguishability",
    "export_companion_bundle",
    "export_companion_csv",
    "export_excel_v02",
    "export_web_bundle",
    "extract_grid_intensity_map",
    "fetch_open_meteo_hourly",
    "filter_public_companion",
    "filter_public_release",
    "format_notation",
    "format_plain_gloss",
    "fuel_lookup_exergy_factor",
    "generate_audit_roadmap",
    "handle_api_request",
    "haversine_km",
    "import_energy_star_csv",
    "import_ghg_protocol_csv",
    "import_iso50001_audit_csv",
    "load_assets_csv",
    "load_benchmark",
    "load_record_schema",
    "load_sources",
    "load_temperature_dictionary",
    "load_vocab",
    "load_weather_csv",
    "lookup_temperature_dictionary",
    "match_waste_heat_symbiosis",
    "normalize_method_id",
    "parse_ledger_notation",
    "petela_solar_exergy_factor_c",
    "query_companion_table",
    "query_sqlite",
    "read_csv",
    "read_jsonl",
    "read_parquet",
    "read_sqlite_records",
    "recompute_record_t0",
    "recompute_records_t0",
    "reference_symbiosis_assets",
    "render_audit_roadmap_markdown",
    "render_blindness_markdown",
    "render_wedge_markdown",
    "resolve_temperature_state",
    "run_build",
    "run_reference_solver",
    "run_symbiosis_scenario",
    "run_wedge_scenario",
    "screen_thermal_storage_tiers",
    "sensible_logmean_exergy_factor_c",
    "serve_http",
    "steam_saturation_c_from_pressure",
    "summarize_wedge_by_group",
    "to_mwh",
    "validate_records",
    "validate_state_pack",
    "verify_ledger_notation",
    "write_companion_tables",
    "write_csv",
    "write_jsonl",
    "write_parquet",
    "write_sqlite",
    "write_wedge_brief",
]
