"""Executive brief and structured JSON payload builder for Mechanism A (Exergy Wedge)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Sequence

from .electrification import (
    DEFAULT_BOILER_EFF_HHV,
    DEFAULT_OPERATING_HOURS,
    DEFAULT_SECOND_LAW_EFF_HIGH,
    DEFAULT_SECOND_LAW_EFF_LOW,
    MAX_PRACTICAL_COP,
    NATURAL_GAS_EMISSIONS_GCO2E_PER_KWH_HHV,
    ElectrificationOpportunity,
    analyze_electrification_wedge,
    summarize_wedge_by_group,
)
from .models import LedgerRecord
from .storage import read_sqlite_records

_DEFAULT_TITLE = "Exergy Wedge Electrification Brief"


def _fmt_interval(
    low: float | None, high: float | None, unit: str = "", digits: int = 2
) -> str:
    if low is None:
        return "N/A"
    suffix = f" {unit}" if unit else ""
    if high is None:
        return f">={low:.{digits}f}{suffix}"
    if abs(high - low) < 10 ** (-digits - 1):
        return f"{low:.{digits}f}{suffix}"
    return f"{low:.{digits}f}-{high:.{digits}f}{suffix}"


def _totals_block(opps: Sequence[ElectrificationOpportunity]) -> dict[str, Any]:
    has_open = any(o.accessible_exergy_mwh_high is None for o in opps)
    em = [o for o in opps if o.emissions_avoided_tco2e_low is not None]
    return {
        "opportunity_count": len(opps),
        "useful_heat_twh": sum(o.useful_heat_mwh for o in opps) / 1e6,
        "displaced_fossil_final_twh": sum(o.displaced_fossil_final_mwh for o in opps)
        / 1e6,
        "accessible_exergy_twh_low": sum(o.accessible_exergy_mwh_low for o in opps)
        / 1e6,
        "accessible_exergy_twh_high": None
        if has_open
        else sum(o.accessible_exergy_mwh_high or 0.0 for o in opps) / 1e6,
        "has_open_upper": has_open,
        "electricity_needed_twh_low": sum(o.electricity_needed_mwh_low for o in opps)
        / 1e6,
        "electricity_needed_twh_high": sum(o.electricity_needed_mwh_high for o in opps)
        / 1e6,
        "exergy_wedge_saved_twh_low": sum(o.exergy_wedge_saved_mwh_low for o in opps)
        / 1e6,
        "exergy_wedge_saved_twh_high": sum(o.exergy_wedge_saved_mwh_high for o in opps)
        / 1e6,
        "resistance_electricity_avoided_twh_low": sum(
            o.resistance_electricity_avoided_mwh_low for o in opps
        )
        / 1e6,
        "resistance_electricity_avoided_twh_high": sum(
            o.resistance_electricity_avoided_mwh_high for o in opps
        )
        / 1e6,
        "avoided_grid_capacity_gw_low": sum(
            o.avoided_grid_capacity_mw_low for o in opps
        )
        / 1e3,
        "avoided_grid_capacity_gw_high": sum(
            o.avoided_grid_capacity_mw_high for o in opps
        )
        / 1e3,
        "emissions_avoided_mtco2e_low": sum(
            o.emissions_avoided_tco2e_low or 0.0 for o in em
        )
        / 1e6
        if em
        else None,
        "emissions_avoided_mtco2e_high": sum(
            o.emissions_avoided_tco2e_high or 0.0 for o in em
        )
        / 1e6
        if em
        else None,
    }


def build_wedge_summary_payload(
    records: Sequence[LedgerRecord],
    *,
    geo_code: str | None = None,
    title: str = _DEFAULT_TITLE,
) -> dict[str, Any]:
    """Build structured JSON-serializable summary of Exergy Wedge opportunities."""
    opps = analyze_electrification_wedge(records, geo_code=geo_code)
    return {
        "title": title,
        "scope": {"geo_code": geo_code or "ALL"},
        "totals": _totals_block(opps),
        "by_thermal_tier": summarize_wedge_by_group(opps, group_by="thermal_tier"),
        "by_top_sectors": summarize_wedge_by_group(opps, group_by="sector_code")[:10],
        "top_opportunities": [opp.to_dict() for opp in opps[:15]],
        "screening_assumptions": {
            "eta_second_law_low": DEFAULT_SECOND_LAW_EFF_LOW,
            "eta_second_law_high": DEFAULT_SECOND_LAW_EFF_HIGH,
            "default_boiler_eff_hhv": DEFAULT_BOILER_EFF_HHV,
            "natural_gas_emissions_gco2e_per_kwh_hhv": NATURAL_GAS_EMISSIONS_GCO2E_PER_KWH_HHV,
            "max_practical_cop": MAX_PRACTICAL_COP,
            "operating_hours_per_year": DEFAULT_OPERATING_HOURS,
            "caveat": (
                "Screening-level thermodynamic bounds derived from sector-aggregate "
                "temperature bins and default second-law efficiencies. These figures "
                "are not site-specific measurements, equipment quotes, or engineering "
                "design certifications."
            ),
        },
    }


def render_wedge_markdown(payload: dict[str, Any]) -> str:
    """Render an Exergy Wedge summary payload as a GitHub-flavored Markdown brief."""
    t, a = payload["totals"], payload["screening_assumptions"]
    lines: list[str] = [
        f"# {payload['title']}",
        "",
        f"**Scope:** `{payload['scope']['geo_code']}` | **Useful-Heat Streams Analyzed:** {t['opportunity_count']}",
        "",
        "## Executive Summary",
        "",
        (
            f"Electrifying **{t['useful_heat_twh']:.1f} TWh_th** of industrial useful heat "
            f"(currently requiring **{t['displaced_fossil_final_twh']:.1f} TWh** of final fuel) "
            f"needs **{_fmt_interval(t['electricity_needed_twh_low'], t['electricity_needed_twh_high'], 'TWh_e')}** "
            f"instead of 1:1 resistance heat. That Exergy Wedge cuts final energy demand by "
            f"**{_fmt_interval(t['exergy_wedge_saved_twh_low'], t['exergy_wedge_saved_twh_high'], 'TWh')}**, "
            f"avoids **{_fmt_interval(t['avoided_grid_capacity_gw_low'], t['avoided_grid_capacity_gw_high'], 'GW')}** "
            f"of grid generation capacity (at {a['operating_hours_per_year']:.0f} h/yr), and reduces emissions by "
            f"**{_fmt_interval(t['emissions_avoided_mtco2e_low'], t['emissions_avoided_mtco2e_high'], 'MtCO2e')}**."
        ),
        "",
        "| Metric | Value / Interval |",
        "| --- | --- |",
        f"| Useful Heat Demand | {t['useful_heat_twh']:.2f} TWh_th |",
        f"| Displaced Fossil Final Energy | {t['displaced_fossil_final_twh']:.2f} TWh |",
        f"| Accessible Exergy | {_fmt_interval(t['accessible_exergy_twh_low'], t['accessible_exergy_twh_high'], 'TWh_ex')} |",
        f"| Electricity Needed | {_fmt_interval(t['electricity_needed_twh_low'], t['electricity_needed_twh_high'], 'TWh_e')} |",
        f"| Exergy Wedge (Final Energy Saved) | {_fmt_interval(t['exergy_wedge_saved_twh_low'], t['exergy_wedge_saved_twh_high'], 'TWh')} |",
        f"| Avoided Grid Capacity vs Resistance | {_fmt_interval(t['avoided_grid_capacity_gw_low'], t['avoided_grid_capacity_gw_high'], 'GW')} |",
        f"| Emissions Avoided | {_fmt_interval(t['emissions_avoided_mtco2e_low'], t['emissions_avoided_mtco2e_high'], 'MtCO2e')} |",
        "",
        "## Breakdown by Thermal Tier",
        "",
        "| Thermal Tier | Streams | Useful Heat (TWh_th) | Electricity Needed (TWh_e) | Exergy Wedge Saved (TWh) | Avoided Grid (GW) | Emissions Avoided (MtCO2e) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in payload["by_thermal_tier"]:
        lines.append(
            f"| `{r['thermal_tier']}` | {r['count']} | {r['useful_heat_twh']:.2f} | "
            f"{_fmt_interval(r['electricity_needed_twh_low'], r['electricity_needed_twh_high'])} | "
            f"{_fmt_interval(r['exergy_wedge_saved_twh_low'], r['exergy_wedge_saved_twh_high'])} | "
            f"{_fmt_interval(r['avoided_grid_capacity_gw_low'], r['avoided_grid_capacity_gw_high'])} | "
            f"{_fmt_interval(r['emissions_avoided_mtco2e_low'], r['emissions_avoided_mtco2e_high'])} |"
        )
    lines.extend(
        [
            "",
            "## Top Sectors",
            "",
            "| Sector | Streams | Useful Heat (TWh_th) | Exergy Wedge Saved (TWh) | Avoided Grid (GW) |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for r in payload["by_top_sectors"]:
        lines.append(
            f"| `{r['sector_code']}` | {r['count']} | {r['useful_heat_twh']:.2f} | "
            f"{_fmt_interval(r['exergy_wedge_saved_twh_low'], r['exergy_wedge_saved_twh_high'])} | "
            f"{_fmt_interval(r['avoided_grid_capacity_gw_low'], r['avoided_grid_capacity_gw_high'])} |"
        )
    lines.extend(
        [
            "",
            "## Top 15 Electrification Opportunities (Merit Order)",
            "",
            "| Rank | Geo | Sector | Stream | Temp | Modeled COP range | Wedge Saved (TWh) | Notation | Source |",
            "| ---: | --- | --- | --- | --- | ---: | ---: | --- | --- |",
        ]
    )
    for idx, opp in enumerate(payload["top_opportunities"], start=1):
        label = (opp.get("source_label") or opp["chain_id"]).replace("|", "/")
        notation = (opp.get("notation") or "N/A").replace("|", "/")
        lines.append(
            f"| {idx} | {opp['geo_code']} | `{opp['sector_code']}` | {label} | {opp['temp_label']} | "
            f"{_fmt_interval(opp['practical_cop_low'], opp['practical_cop_high'])} | "
            f"{_fmt_interval(opp['exergy_wedge_saved_mwh_low'] / 1e6, opp['exergy_wedge_saved_mwh_high'] / 1e6)} | "
            f"{notation} | `{opp['source_id']}` |"
        )
    lines.extend(
        [
            "",
            "## Screening Assumptions & Caveats",
            "",
            f"- Second-law heat-pump efficiency interval: `{a['eta_second_law_low']:.2f}-{a['eta_second_law_high']:.2f}` times the reciprocal of the applicable exergy factor (capped at `COP <= {a['max_practical_cop']:.1f}`).",
            "- For isothermal service, the reciprocal is the reversible heating COP ceiling between the stated service temperature and reference T0. It is not a minimum or a prediction of equipment COP.",
            f"- Fallback boiler HHV efficiency (only when no linked `final` stage exists in `chain_id`): `{a['default_boiler_eff_hhv']:.2f}`.",
            f"- Reference natural gas combustion factor (HHV): `{a['natural_gas_emissions_gco2e_per_kwh_hhv']:.1f} gCO2e/kWh`.",
            f"- Capacity factor denominator: `{a['operating_hours_per_year']:.0f} h/yr`.",
            f"- **Caveat:** {a['caveat']}",
            "",
        ]
    )
    return "\n".join(lines)


def write_wedge_brief(
    db_path: Path,
    output_md: Path,
    *,
    output_json: Path | None = None,
    geo_code: str | None = None,
    title: str | None = None,
) -> dict[str, Any]:
    """Read SQLite ledger, generate Exergy Wedge brief, and write Markdown/JSON outputs."""
    records = read_sqlite_records(db_path)
    payload = build_wedge_summary_payload(
        records, geo_code=geo_code, title=title or _DEFAULT_TITLE
    )
    output_md.parent.mkdir(parents=True, exist_ok=True)
    output_md.write_text(render_wedge_markdown(payload), encoding="utf-8")
    if output_json is not None:
        output_json.parent.mkdir(parents=True, exist_ok=True)
        output_json.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    return payload
