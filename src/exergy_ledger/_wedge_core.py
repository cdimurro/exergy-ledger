"""Mechanism A defaults, thermal-tier classification, and the opportunity model.

All default efficiencies, emission factors, and operating hours declared here are
screening-level thermodynamic defaults - never site-specific measurements.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Iterable

from .models import LedgerRecord

DEFAULT_SECOND_LAW_EFF_LOW: float = 0.40
DEFAULT_SECOND_LAW_EFF_HIGH: float = 0.55
DEFAULT_BOILER_EFF_HHV: float = 0.85
NATURAL_GAS_EMISSIONS_GCO2E_PER_KWH_HHV: float = 182.0
MAX_PRACTICAL_COP: float = 7.0
DEFAULT_OPERATING_HOURS: float = 6000.0

EU27_ISO3: frozenset[str] = frozenset(
    "AUT BEL BGR CYP CZE DEU DNK ESP EST FIN FRA GRC HRV HUN IRL "
    "ITA LTU LUX LVA MLT NLD POL PRT ROU SVK SVN SWE".split()
)
_HP_TIERS = frozenset(
    {"heat_pump_prime", "high_temp_heat_pump", "hybrid_mvr_thermal_battery"}
)


def _extract_grid_intensity_with_sources(
    records: Iterable[LedgerRecord],
) -> tuple[dict[str, float], dict[str, str]]:
    """Return latest grid intensity (gCO2e/kWh_e) and provenance per geo_code."""
    latest: dict[str, tuple[str, float, float, str]] = {}
    for rec in records:
        params = rec.parsed_transform_params()
        key = (
            "emissions_intensity_gco2e_per_kwh"
            if rec.source_id == "SRC-EMBER"
            else ("co2e_kg_per_mwh" if rec.source_id == "SRC-EGRID" else None)
        )
        raw = params.get(key) if key else None
        if raw is None:
            continue
        val = float(raw)
        if not math.isfinite(val) or val < 0.0:
            continue
        e = rec.energy_mwh
        w = float(e) if e is not None and math.isfinite(e) and e > 0.0 else 0.0
        prev = latest.get(rec.geo_code)
        if prev is None or rec.period_start >= prev[0]:
            latest[rec.geo_code] = (rec.period_start, val, w, rec.source_id)

    intensities = {geo: item[1] for geo, item in latest.items()}
    sources = {geo: item[3] for geo, item in latest.items()}
    if "EU27" not in intensities:
        eu = [latest[g] for g in EU27_ISO3 if g in latest]
        if eu:
            tw = sum(e[2] for e in eu)
            intensities["EU27"] = (
                sum(e[1] * e[2] for e in eu) / tw
                if tw > 0.0
                else sum(e[1] for e in eu) / len(eu)
            )
            sources["EU27"] = "SRC-EMBER (EU27 generation-weighted)"
    return intensities, sources


def extract_grid_intensity_map(records: Iterable[LedgerRecord]) -> dict[str, float]:
    """Extract latest grid emissions intensity (gCO2e/kWh_e) per geo_code."""
    return _extract_grid_intensity_with_sources(records)[0]


def classify_thermal_tier(
    source_c: float | None,
    source_c_min: float | None,
    source_c_max: float | None,
    fx_high_open: bool,
) -> str:
    """Classify a thermal demand into its electrification technology tier."""
    upper_c = source_c_max if source_c_max is not None else source_c
    if fx_high_open or upper_c is None:
        return "direct_electric_furnace_molecular"
    if upper_c <= 100.0:
        return "heat_pump_prime"
    if upper_c <= 200.0:
        return "high_temp_heat_pump"
    if upper_c <= 400.0:
        return "hybrid_mvr_thermal_battery"
    return "direct_electric_furnace_molecular"


def _format_temp_label(rec: LedgerRecord, fx_high_open: bool) -> str:
    if rec.source_c is not None:
        return f"{rec.source_c:g} C"
    if fx_high_open and rec.source_c_min is not None:
        return f">{rec.source_c_min:g} C"
    if rec.source_c_min is not None and rec.source_c_max is not None:
        return f"{rec.source_c_min:g}-{rec.source_c_max:g} C"
    return "unspecified"


def _clamped_cop(eta: float, fx: float) -> float:
    return (
        MAX_PRACTICAL_COP if fx <= 0.0 else max(1.0, min(MAX_PRACTICAL_COP, eta / fx))
    )


@dataclass(frozen=True)
class ElectrificationOpportunity:
    """Interval-safe thermodynamic electrification analysis for one useful-heat stream."""

    record_id: str
    chain_id: str
    geo_code: str
    sector_code: str
    source_label: str | None
    source_id: str
    period_start: str
    thermal_tier: str
    temp_label: str
    sink_c: float
    useful_heat_mwh: float
    displaced_fossil_final_mwh: float
    fx_low: float
    fx_high: float | None
    fx_high_open: bool
    accessible_exergy_mwh_low: float
    accessible_exergy_mwh_high: float | None
    carnot_cop_at_upper: float | None
    practical_cop_low: float
    practical_cop_high: float
    electricity_needed_mwh_low: float
    electricity_needed_mwh_high: float
    exergy_wedge_saved_mwh_low: float
    exergy_wedge_saved_mwh_high: float
    resistance_electricity_avoided_mwh_low: float
    resistance_electricity_avoided_mwh_high: float
    avoided_grid_capacity_mw_low: float
    avoided_grid_capacity_mw_high: float
    grid_intensity_gco2e_per_kwh: float | None
    grid_intensity_source: str
    breakeven_cop_for_emissions: float | None
    emissions_avoided_tco2e_low: float | None
    emissions_avoided_tco2e_high: float | None
    notation: str | None
    merit_score: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _merit_score(
    wedge_lo: float, wedge_hi: float, fx_rep: float, grid_int: float | None
) -> float:
    mid_twh = 0.5 * (wedge_lo + wedge_hi) / 1e6
    if mid_twh <= 0.0:
        return round(mid_twh * 10.0, 4)
    q_fac = max(0.1, 1.0 - fx_rep)
    g_fac = max(0.1, 1.0 / (1.0 + grid_int / 250.0)) if grid_int is not None else 0.5
    return round(mid_twh * q_fac * g_fac * 100.0, 4)
