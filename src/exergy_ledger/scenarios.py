"""Labeled Modeled Scenarios Layer (assumptions tables & sensitivity ranges).

Separates modeled screening scenarios (assumed COPs, operating hours, synthetic
archetypes) from verified Layer 1-3 empirical ledger facts.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Sequence

from .constants import CANONICAL_T0_C
from .electrification import (
    DEFAULT_BOILER_EFF_HHV,
    DEFAULT_OPERATING_HOURS,
    DEFAULT_SECOND_LAW_EFF_HIGH,
    DEFAULT_SECOND_LAW_EFF_LOW,
    MAX_PRACTICAL_COP,
    NATURAL_GAS_EMISSIONS_GCO2E_PER_KWH_HHV,
    analyze_electrification_wedge,
    summarize_wedge_by_group,
)
from .models import LedgerRecord
from .symbiosis import (
    GAS_BOILER_EFFICIENCY,
    GAS_EMISSIONS_TCO2E_PER_MWH_HHV,
    ThermalAsset,
    match_waste_heat_symbiosis,
    reference_symbiosis_assets,
)
from .wedge_report import _totals_block, build_wedge_summary_payload


def _wedge_assumptions_table(
    *,
    eta_low: float,
    eta_high: float,
    boiler_eff: float,
    hours: float,
) -> list[dict[str, Any]]:
    return [
        {
            "parameter": "Heat-pump second-law efficiency (eta_II)",
            "baseline_value": f"{eta_low:.2f}-{eta_high:.2f}",
            "sensitivity_low": "0.35",
            "sensitivity_high": "0.60",
            "unit": "fraction of Carnot COP",
            "basis_and_caveat": "Screening literature band; varies by refrigerant, lift, and part-load.",
        },
        {
            "parameter": "Maximum practical COP ceiling",
            "baseline_value": f"{MAX_PRACTICAL_COP:.1f}",
            "sensitivity_low": "5.0",
            "sensitivity_high": "7.0",
            "unit": "dimensionless",
            "basis_and_caveat": "Prevents unphysical divergence near T0.",
        },
        {
            "parameter": "Fallback displaced boiler efficiency (HHV)",
            "baseline_value": f"{boiler_eff:.2f}",
            "sensitivity_low": "0.75",
            "sensitivity_high": "0.92",
            "unit": "MWh_th / MWh_HHV",
            "basis_and_caveat": "Used only when no linked final-stage chain record exists.",
        },
        {
            "parameter": "Annual equivalent operating hours",
            "baseline_value": f"{hours:.0f}",
            "sensitivity_low": "4000",
            "sensitivity_high": "8000",
            "unit": "h/yr",
            "basis_and_caveat": "Translates annual TWh_e avoided into average GW capacity.",
        },
        {
            "parameter": "Grid & natural gas carbon intensities",
            "baseline_value": f"Grid: Ember/eGRID; Gas: {NATURAL_GAS_EMISSIONS_GCO2E_PER_KWH_HHV:.0f}",
            "sensitivity_low": "50% cleaner grid",
            "sensitivity_high": "marginal fossil grid",
            "unit": "gCO2e/kWh",
            "basis_and_caveat": "Annual-average intensity; not marginal hourly dispatch.",
        },
    ]


def run_wedge_scenario(
    records: Sequence[LedgerRecord],
    *,
    geo_code: str | None = None,
    sector_code: str | None = None,
    max_temp_c: float | None = None,
    title: str = "Scenario: Industrial Heat Electrification Exergy Wedge",
) -> dict[str, Any]:
    """Run Exergy Wedge as an explicitly labeled modeled scenario with sensitivity."""
    base = build_wedge_summary_payload(records, geo_code=geo_code, title=title)
    if sector_code is not None or max_temp_c is not None:
        filtered = analyze_electrification_wedge(
            records, geo_code=geo_code, sector_code=sector_code, max_temp_c=max_temp_c
        )
        base["totals"] = _totals_block(filtered)
        base["by_thermal_tier"] = summarize_wedge_by_group(filtered, "thermal_tier")
        base["by_top_sectors"] = summarize_wedge_by_group(filtered, "sector_code")[:10]
        base["top_opportunities"] = [o.to_dict() for o in filtered[:15]]
        base["scope"]["sector_code"] = sector_code
        base["scope"]["max_temp_c"] = max_temp_c

    cases = [
        ("conservative", 0.35, 0.35, 8000.0),
        (
            "baseline",
            DEFAULT_SECOND_LAW_EFF_LOW,
            DEFAULT_SECOND_LAW_EFF_HIGH,
            DEFAULT_OPERATING_HOURS,
        ),
        ("optimistic", 0.60, 0.60, 4000.0),
    ]
    sensitivity: dict[str, dict[str, Any]] = {}
    for label, e_lo, e_hi, hrs in cases:
        opps = analyze_electrification_wedge(
            records,
            geo_code=geo_code,
            sector_code=sector_code,
            max_temp_c=max_temp_c,
            eta_second_law_low=e_lo,
            eta_second_law_high=e_hi,
            operating_hours=hrs,
        )
        tot = _totals_block(opps)
        sensitivity[label] = {
            "eta_second_law": [e_lo, e_hi],
            "operating_hours_per_year": hrs,
            "electricity_needed_twh": [
                round(tot["electricity_needed_twh_low"], 2),
                round(tot["electricity_needed_twh_high"], 2),
            ],
            "exergy_wedge_saved_twh": [
                round(tot["exergy_wedge_saved_twh_low"], 2),
                round(tot["exergy_wedge_saved_twh_high"], 2),
            ],
            "avoided_grid_capacity_gw": [
                round(tot["avoided_grid_capacity_gw_low"], 2),
                round(tot["avoided_grid_capacity_gw_high"], 2),
            ],
            "emissions_avoided_mtco2e": (
                [
                    round(tot["emissions_avoided_mtco2e_low"], 2),
                    round(tot["emissions_avoided_mtco2e_high"], 2),
                ]
                if tot["emissions_avoided_mtco2e_low"] is not None
                else None
            ),
        }

    return {
        "layer": "modeled_scenario",
        "scenario_id": "electrification_exergy_wedge_v1",
        "is_verified_empirical_core": False,
        "audit_status": "unaudited_screening_model",
        **base,
        "assumptions_table": _wedge_assumptions_table(
            eta_low=DEFAULT_SECOND_LAW_EFF_LOW,
            eta_high=DEFAULT_SECOND_LAW_EFF_HIGH,
            boiler_eff=DEFAULT_BOILER_EFF_HHV,
            hours=DEFAULT_OPERATING_HOURS,
        ),
        "sensitivity_ranges": sensitivity,
    }


def run_symbiosis_scenario(
    assets: Sequence[ThermalAsset] | None = None,
    *,
    max_distance_km: float = 10.0,
    min_pinch_k: float = 10.0,
    allow_heat_pump_boost: bool = True,
    sink_c: float = CANONICAL_T0_C,
    limit: int = 25,
) -> dict[str, Any]:
    """Run waste-heat symbiosis matching as a labeled scenario with sensitivity."""
    using_synthetic = assets is None
    asset_list = list(assets) if assets is not None else reference_symbiosis_assets()
    matches = match_waste_heat_symbiosis(
        asset_list,
        max_distance_km=max_distance_km,
        min_pinch_k=min_pinch_k,
        allow_heat_pump_boost=allow_heat_pump_boost,
        sink_c=sink_c,
    )

    sensitivity_grid = [
        ("tight_5km_direct_only", 5.0, 15.0, False),
        ("baseline_10km_hp_boost", max_distance_km, min_pinch_k, allow_heat_pump_boost),
        ("regional_25km_relaxed_pinch", 25.0, 5.0, True),
    ]
    sensitivity: dict[str, dict[str, Any]] = {}
    for name, d_km, p_k, hp in sensitivity_grid:
        m_set = match_waste_heat_symbiosis(
            asset_list,
            max_distance_km=d_km,
            min_pinch_k=p_k,
            allow_heat_pump_boost=hp,
            sink_c=sink_c,
        )
        sensitivity[name] = {
            "max_distance_km": d_km,
            "min_pinch_k": p_k,
            "allow_heat_pump_boost": hp,
            "match_count": len(m_set),
            "total_matched_heat_gwh": round(
                sum(m.matched_heat_mwh for m in m_set) / 1e3, 2
            ),
            "total_recovered_exergy_gwh": round(
                sum(m.recovered_exergy_mwh for m in m_set) / 1e3, 2
            ),
        }

    assumptions_table = [
        {
            "parameter": "Asset dataset provenance",
            "baseline_value": "10 synthetic industrial-park archetypes"
            if using_synthetic
            else "User-supplied facility CSV",
            "unit": "assets",
            "basis_and_caveat": "Synthetic park illustrates methodology only; not empirical plant inventory."
            if using_synthetic
            else "Facility screening CSV.",
        },
        {
            "parameter": "Maximum piping distance",
            "baseline_value": f"{max_distance_km:.1f}",
            "sensitivity_low": "5.0",
            "sensitivity_high": "25.0",
            "unit": "km (Haversine)",
            "basis_and_caveat": "Great-circle proxy; excludes routing, right-of-way, and piping CAPEX.",
        },
        {
            "parameter": "Minimum pinch temperature approach",
            "baseline_value": f"{min_pinch_k:.1f}",
            "sensitivity_low": "5.0",
            "sensitivity_high": "15.0",
            "unit": "K",
            "basis_and_caveat": "Heat-exchanger approach threshold for direct heat transfer.",
        },
        {
            "parameter": "Displaced gas boiler efficiency & emissions",
            "baseline_value": f"{GAS_BOILER_EFFICIENCY:.2f} / {GAS_EMISSIONS_TCO2E_PER_MWH_HHV:.3f}",
            "unit": "eff / tCO2e per MWh_HHV",
            "basis_and_caveat": "Screening counterfactual for avoided gas emissions.",
        },
    ]

    return {
        "layer": "modeled_scenario",
        "scenario_id": "waste_heat_symbiosis_screening_v1",
        "is_verified_empirical_core": False,
        "synthetic_archetypes_used": using_synthetic,
        "data_basis": "10_synthetic_industrial_park_archetypes"
        if using_synthetic
        else "user_facility_csv",
        "asset_count": len(asset_list),
        "match_count": len(matches),
        "assumptions_table": assumptions_table,
        "sensitivity_ranges": sensitivity,
        "matches": [asdict(m) for m in matches[:limit]],
    }
