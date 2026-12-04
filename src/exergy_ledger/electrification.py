"""Mechanism A: Exergy Wedge electrification, capital-efficiency & merit-order engine.

All default efficiencies, emission factors, and operating hours declared here are
screening-level thermodynamic defaults — never site-specific measurements.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Iterable, Sequence

from .constants import CANONICAL_T0_C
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


def analyze_electrification_wedge(
    records: Sequence[LedgerRecord],
    *,
    max_temp_c: float | None = None,
    geo_code: str | None = None,
    sector_code: str | None = None,
    include_reference: bool = False,
    grid_intensity_override: float | None = None,
    eta_second_law_low: float = DEFAULT_SECOND_LAW_EFF_LOW,
    eta_second_law_high: float = DEFAULT_SECOND_LAW_EFF_HIGH,
    operating_hours: float = DEFAULT_OPERATING_HOURS,
) -> list[ElectrificationOpportunity]:
    """Evaluate interval-safe electrification wedge and merit order for useful heat."""
    if not (0.0 < eta_second_law_low <= eta_second_law_high <= 1.0):
        raise ValueError("eta_second_law bounds must satisfy 0 < low <= high <= 1")
    if not math.isfinite(operating_hours) or operating_hours <= 0.0:
        raise ValueError("operating_hours must be finite and positive")
    if grid_intensity_override is not None and (
        not math.isfinite(grid_intensity_override) or grid_intensity_override < 0.0
    ):
        raise ValueError("grid_intensity_override must be finite and non-negative")

    grid_map, grid_src = _extract_grid_intensity_with_sources(records)
    final_by_chain: dict[str, float] = {}
    for rec in records:
        e = rec.energy_mwh
        if rec.stage == "final" and e is not None and math.isfinite(e) and e > 0.0:
            final_by_chain[rec.chain_id] = final_by_chain.get(rec.chain_id, 0.0) + e

    out: list[ElectrificationOpportunity] = []
    for rec in records:
        if rec.stage != "useful" or rec.stream_type != "heat":
            continue
        if rec.data_quality_flag == "example" or (
            not include_reference and rec.data_quality_flag == "reference_calculation"
        ):
            continue
        if (
            rec.energy_mwh is None
            or not math.isfinite(rec.energy_mwh)
            or rec.energy_mwh <= 0.0
        ):
            continue
        if (geo_code and rec.geo_code != geo_code) or (
            sector_code and rec.sector_code != sector_code
        ):
            continue

        if rec.fx is not None:
            fx_lo, fx_hi, fx_open = float(rec.fx), float(rec.fx), False
        elif rec.fx_low is not None:
            fx_lo = float(rec.fx_low)
            fx_hi = float(rec.fx_high) if rec.fx_high is not None else None
            fx_open = bool(rec.fx_high_open)
        else:
            continue

        up_c = rec.source_c_max if rec.source_c_max is not None else rec.source_c
        if max_temp_c is not None and (fx_open or up_c is None or up_c > max_temp_c):
            continue

        tier = classify_thermal_tier(
            rec.source_c, rec.source_c_min, rec.source_c_max, fx_open
        )
        q = float(rec.energy_mwh)
        displaced = final_by_chain.get(rec.chain_id, q / DEFAULT_BOILER_EFF_HHV)
        acc_lo = (
            float(rec.accessible_exergy_mwh_low)
            if rec.accessible_exergy_mwh_low is not None
            else q * fx_lo
        )
        acc_hi = (
            float(rec.accessible_exergy_mwh_high)
            if rec.accessible_exergy_mwh_high is not None
            else (q * fx_hi if fx_hi is not None else None)
        )
        carnot_up = 1.0 / fx_hi if (not fx_open and fx_hi and fx_hi > 0.0) else None
        if tier in _HP_TIERS:
            cop_lo = _clamped_cop(
                eta_second_law_low, fx_hi if fx_hi is not None else fx_lo
            )
            cop_hi = _clamped_cop(eta_second_law_high, fx_lo)
        else:
            cop_lo, cop_hi = 1.0, 1.0

        el_lo, el_hi = q / cop_hi, q / cop_lo
        w_lo, w_hi = displaced - el_hi, displaced - el_lo
        r_lo, r_hi = q - el_hi, q - el_lo
        if grid_intensity_override is not None:
            g_int, g_src = float(grid_intensity_override), "override"
        else:
            g_int = grid_map.get(rec.geo_code)
            g_src = grid_src.get(rec.geo_code, "unavailable")

        if g_int is not None:
            be: float | None = g_int / (
                NATURAL_GAS_EMISSIONS_GCO2E_PER_KWH_HHV / (q / displaced)
            )
            gas_t = displaced * NATURAL_GAS_EMISSIONS_GCO2E_PER_KWH_HHV / 1000.0
            em_lo: float | None = gas_t - (el_hi * g_int / 1000.0)
            em_hi: float | None = gas_t - (el_lo * g_int / 1000.0)
        else:
            be = em_lo = em_hi = None

        out.append(
            ElectrificationOpportunity(
                rec.record_id,
                rec.chain_id,
                rec.geo_code,
                rec.sector_code,
                rec.source_label,
                rec.source_id,
                rec.period_start,
                tier,
                _format_temp_label(rec, fx_open),
                CANONICAL_T0_C if rec.sink_c is None else float(rec.sink_c),
                q,
                displaced,
                fx_lo,
                fx_hi,
                fx_open,
                acc_lo,
                acc_hi,
                carnot_up,
                cop_lo,
                cop_hi,
                el_lo,
                el_hi,
                w_lo,
                w_hi,
                r_lo,
                r_hi,
                r_lo / operating_hours,
                r_hi / operating_hours,
                g_int,
                g_src,
                be,
                em_lo,
                em_hi,
                rec.notation,
                _merit_score(w_lo, w_hi, fx_hi if fx_hi is not None else fx_lo, g_int),
            )
        )

    out.sort(
        key=lambda o: (o.merit_score, o.useful_heat_mwh, o.record_id), reverse=True
    )
    return out


def summarize_wedge_by_group(
    opportunities: Sequence[ElectrificationOpportunity],
    group_by: str = "thermal_tier",
) -> list[dict[str, Any]]:
    """Aggregate electrification wedge metrics by thermal_tier, geo_code, or sector_code."""
    if group_by not in {"thermal_tier", "geo_code", "sector_code"}:
        raise ValueError(f"unsupported group_by={group_by!r}")
    buckets: dict[str, list[ElectrificationOpportunity]] = {}
    for opp in opportunities:
        buckets.setdefault(getattr(opp, group_by), []).append(opp)

    rows: list[dict[str, Any]] = []
    for key, items in buckets.items():
        has_open = any(i.accessible_exergy_mwh_high is None for i in items)
        em = [i for i in items if i.emissions_avoided_tco2e_low is not None]
        rows.append(
            {
                group_by: key,
                "count": len(items),
                "useful_heat_twh": sum(i.useful_heat_mwh for i in items) / 1e6,
                "displaced_fossil_final_twh": sum(
                    i.displaced_fossil_final_mwh for i in items
                )
                / 1e6,
                "accessible_exergy_twh_low": sum(
                    i.accessible_exergy_mwh_low for i in items
                )
                / 1e6,
                "accessible_exergy_twh_high": None
                if has_open
                else sum(i.accessible_exergy_mwh_high or 0.0 for i in items) / 1e6,
                "has_open_upper": has_open,
                "electricity_needed_twh_low": sum(
                    i.electricity_needed_mwh_low for i in items
                )
                / 1e6,
                "electricity_needed_twh_high": sum(
                    i.electricity_needed_mwh_high for i in items
                )
                / 1e6,
                "exergy_wedge_saved_twh_low": sum(
                    i.exergy_wedge_saved_mwh_low for i in items
                )
                / 1e6,
                "exergy_wedge_saved_twh_high": sum(
                    i.exergy_wedge_saved_mwh_high for i in items
                )
                / 1e6,
                "avoided_grid_capacity_gw_low": sum(
                    i.avoided_grid_capacity_mw_low for i in items
                )
                / 1e3,
                "avoided_grid_capacity_gw_high": sum(
                    i.avoided_grid_capacity_mw_high for i in items
                )
                / 1e3,
                "emissions_avoided_mtco2e_low": sum(
                    i.emissions_avoided_tco2e_low or 0.0 for i in em
                )
                / 1e6
                if em
                else None,
                "emissions_avoided_mtco2e_high": sum(
                    i.emissions_avoided_tco2e_high or 0.0 for i in em
                )
                / 1e6
                if em
                else None,
            }
        )
    rows.sort(
        key=lambda r: (r["exergy_wedge_saved_twh_high"], r["useful_heat_twh"]),
        reverse=True,
    )
    return rows
