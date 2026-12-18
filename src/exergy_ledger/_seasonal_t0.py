"""Seasonal T0 climate profiles and v0.5 reference domain benchmarks (SRC-REF-PHYSICS)."""

from __future__ import annotations

from typing import Any, Sequence

from .constants import CANONICAL_T0_C, KELVIN_OFFSET
from .models import LedgerRecord
from .quality import (
    carnot_exergy_factor_c,
    cooling_exergy_factor_c,
    petela_solar_exergy_factor_c,
)
from .recompute import recompute_records_t0

CLIMATE_PROFILES: dict[str, dict[str, float]] = {
    "subarctic_winter": {
        "winter_c": -15.0,
        "spring_c": 2.0,
        "summer_c": 16.0,
        "autumn_c": 3.0,
        "annual_mean_c": 1.5,
    },
    "nordic_winter": {
        "winter_c": -4.0,
        "spring_c": 6.0,
        "summer_c": 18.0,
        "autumn_c": 7.0,
        "annual_mean_c": 6.75,
    },
    "temperate_annual": {
        "winter_c": 4.0,
        "spring_c": 14.0,
        "summer_c": 25.0,
        "autumn_c": 15.0,
        "annual_mean_c": 14.5,
    },
    "continental_summer": {
        "winter_c": -5.0,
        "spring_c": 13.0,
        "summer_c": 30.0,
        "autumn_c": 13.0,
        "annual_mean_c": 12.75,
    },
    "mediterranean": {
        "winter_c": 10.0,
        "spring_c": 18.0,
        "summer_c": 30.0,
        "autumn_c": 20.0,
        "annual_mean_c": 19.5,
    },
    "arid_desert": {
        "winter_c": 12.0,
        "spring_c": 25.0,
        "summer_c": 40.0,
        "autumn_c": 26.0,
        "annual_mean_c": 25.75,
    },
    "tropical_humid": {
        "winter_c": 25.0,
        "spring_c": 28.0,
        "summer_c": 31.0,
        "autumn_c": 28.0,
        "annual_mean_c": 28.0,
    },
}


def evaluate_seasonal_t0_sweep(
    records: Sequence[LedgerRecord],
    *,
    climate_profile: str = "temperate_annual",
) -> dict[str, Any]:
    """Recompute thermal/cooling LedgerRecords across four seasonal T0 ambient states."""

    key = climate_profile.strip().lower()
    if key not in CLIMATE_PROFILES:
        raise ValueError(
            f"Unknown climate_profile '{climate_profile}'. Available: {sorted(CLIMATE_PROFILES)}"
        )
    profile = CLIMATE_PROFILES[key]
    seasons: dict[str, dict[str, Any]] = {}
    for season in ("winter_c", "spring_c", "summer_c", "autumn_c"):
        t0_c = profile[season]
        recomputed = recompute_records_t0(records, sink_c=t0_c)
        fxs = [r.fx for r in recomputed if r.fx is not None]
        exergies = [
            r.accessible_exergy_mwh
            for r in recomputed
            if r.accessible_exergy_mwh is not None
        ]
        seasons[season[:-2]] = {
            "t0_c": t0_c,
            "records_evaluated": len(recomputed),
            "mean_fx": (sum(fxs) / len(fxs)) if fxs else None,
            "total_accessible_exergy_mwh": sum(exergies) if exergies else 0.0,
        }
    return {
        "climate_profile": key,
        "canonical_t0_c": CANONICAL_T0_C,
        "annual_mean_t0_c": profile["annual_mean_c"],
        "seasons": seasons,
    }


def list_reference_domain_benchmarks(
    sink_c: float = CANONICAL_T0_C,
) -> list[dict[str, Any]]:
    """Deterministic physical reference benchmarks (SRC-REF-PHYSICS, geo_code='REF').

    Strictly separated from empirical country/facility statistics; provides
    canonical Second-Law physical baselines for data centers, green H2,
    solar PV, energy storage, synthetic/bio fuels, and industrial processes.
    """

    t0_k = float(sink_c) + KELVIN_OFFSET
    solar_fx = petela_solar_exergy_factor_c(sink_c)
    return [
        {
            "benchmark_id": "REF-DC-LIQUID-CDU",
            "domain": "data_center",
            "label": "AI Data Center Direct-to-Chip Liquid Cooling (45 C return -> 20 C T0)",
            "source_id": "SRC-REF-PHYSICS",
            "geo_code": "REF",
            "data_quality_flag": "reference_calculation",
            "carrier": "heat",
            "source_c": 45.0,
            "sink_c": sink_c,
            "fx": carnot_exergy_factor_c(45.0, sink_c),
            "notes": "Low-grade waste heat suitable for district heat-pump upgrade rather than direct power recovery.",
        },
        {
            "benchmark_id": "REF-DC-CHILLED-AIR",
            "domain": "data_center",
            "label": "Legacy Air-Cooled Data Center Chilled Water (7 C supply vs 30 C ambient)",
            "source_id": "SRC-REF-PHYSICS",
            "geo_code": "REF",
            "data_quality_flag": "reference_calculation",
            "carrier": "cooling",
            "cold_service_c": 7.0,
            "ambient_sink_c": 30.0,
            "fx": cooling_exergy_factor_c(7.0, 30.0),
            "notes": "Minimum reversible chiller work per unit cooling service.",
        },
        {
            "benchmark_id": "REF-H2-PEM-ELECTROLYSIS",
            "domain": "hydrogen",
            "label": "Green Hydrogen PEM Electrolysis (LHV basis, 33.33 kWh/kg, exergy factor 0.98)",
            "source_id": "SRC-REF-PHYSICS",
            "geo_code": "REF",
            "data_quality_flag": "reference_calculation",
            "carrier": "hydrogen",
            "energy_basis": "LHV",
            "fx": 0.98,
            "typical_second_law_efficiency": 0.65,
            "notes": "Thermochemical chemical-exergy basis at 25 C / 1 atm (Szargut).",
        },
        {
            "benchmark_id": "REF-SOLAR-PV-PETELA",
            "domain": "solar_pv",
            "label": "Solar Irradiance Incident on PV Array (Petela exergy factor at T0)",
            "source_id": "SRC-REF-PHYSICS",
            "geo_code": "REF",
            "data_quality_flag": "reference_calculation",
            "carrier": "solar",
            "sink_c": sink_c,
            "fx": solar_fx,
            "typical_second_law_efficiency": 0.22 / solar_fx,
            "notes": "Distinguishes ~93.1% incident radiative exergy quality from ~20-24% silicon PV electrical conversion.",
        },
        {
            "benchmark_id": "REF-BESS-LFP-STORAGE",
            "domain": "energy_storage",
            "label": "Utility LFP Battery Storage (AC-AC round-trip work-to-work exergy)",
            "source_id": "SRC-REF-PHYSICS",
            "geo_code": "REF",
            "data_quality_flag": "reference_calculation",
            "carrier": "electricity",
            "fx": 1.0,
            "typical_second_law_efficiency": 0.86,
            "notes": "Work-to-work storage; round-trip DC+inverter+HVAC loss destroys ~14% of input exergy.",
        },
        {
            "benchmark_id": "REF-CARNOT-THERMAL-STORAGE",
            "domain": "energy_storage",
            "label": "High-Temperature Thermal / Carnot Battery Storage (600 C hot store)",
            "source_id": "SRC-REF-PHYSICS",
            "geo_code": "REF",
            "data_quality_flag": "reference_calculation",
            "carrier": "heat",
            "source_c": 600.0,
            "sink_c": sink_c,
            "fx": carnot_exergy_factor_c(600.0, sink_c),
            "typical_second_law_efficiency": 0.55,
            "notes": "High thermal quality enables steam/power dispatch or direct high-temperature industrial heat.",
        },
        {
            "benchmark_id": "REF-SYNFUEL-EMETHANOL",
            "domain": "synthetic_bio_fuels",
            "label": "Power-to-Methanol (e-CH3OH) Chemical Exergy (LHV basis, fx=1.18)",
            "source_id": "SRC-REF-PHYSICS",
            "geo_code": "REF",
            "data_quality_flag": "reference_calculation",
            "carrier": "methanol",
            "energy_basis": "LHV",
            "fx": 1.18,
            "typical_second_law_efficiency": 0.52,
            "notes": "Szargut standard chemical exergy ratio e_ch/LHV for liquid methanol.",
        },
        {
            "benchmark_id": "REF-BIOFUEL-HEFA-SAF",
            "domain": "synthetic_bio_fuels",
            "label": "Hydroprocessed Esters & Fatty Acids (HEFA Bio-SAF, LHV basis, fx=1.06)",
            "source_id": "SRC-REF-PHYSICS",
            "geo_code": "REF",
            "data_quality_flag": "reference_calculation",
            "carrier": "jet_fuel",
            "energy_basis": "LHV",
            "fx": 1.06,
            "typical_second_law_efficiency": 0.72,
            "notes": "Hydrotreated lipid jet fuel chemical exergy ratio.",
        },
        {
            "benchmark_id": "REF-IND-HTHP-150C",
            "domain": "industrial_process",
            "label": "High-Temperature Steam Heat Pump (150 C steam delivery vs T0)",
            "source_id": "SRC-REF-PHYSICS",
            "geo_code": "REF",
            "data_quality_flag": "reference_calculation",
            "carrier": "heat",
            "source_c": 150.0,
            "sink_c": sink_c,
            "fx": carnot_exergy_factor_c(150.0, sink_c),
            "carnot_cop_ideal": (150.0 + KELVIN_OFFSET)
            / max(1.0, (150.0 + KELVIN_OFFSET) - t0_k),
            "notes": "Industrial MVR/cascade steam-generating heat pump benchmark.",
        },
        {
            "benchmark_id": "REF-IND-EAF-STEEL-1600C",
            "domain": "industrial_process",
            "label": "Electric Arc Furnace Secondary Steelmaking (1600 C melt vs T0)",
            "source_id": "SRC-REF-PHYSICS",
            "geo_code": "REF",
            "data_quality_flag": "reference_calculation",
            "carrier": "heat",
            "source_c": 1600.0,
            "sink_c": sink_c,
            "fx": carnot_exergy_factor_c(1600.0, sink_c),
            "notes": "Ultra-high-temperature industrial heat (>1000 C open-ended bin lower bound fx >= 0.77).",
        },
    ]
