"""Verified Core Reports and Labeled Scenario Reports for Pipeline Output."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Sequence

from .blindness import compute_blindness_index, render_blindness_markdown
from .models import LedgerRecord
from .scenarios import run_symbiosis_scenario, run_wedge_scenario
from .wedge_report import render_wedge_markdown


def build_eu_industrial_heat_summary(
    records: Sequence[LedgerRecord], *, geo_code: str = "EU27"
) -> dict[str, Any]:
    """Compute verified Layer 1-3 Energy vs Exergy summary for industrial useful heat."""
    heat = [
        r
        for r in records
        if r.source_id == "SRC-IHEU"
        and r.geo_code == geo_code
        and r.stage == "useful"
        and r.stream_type == "heat"
        and r.energy_mwh is not None
    ]
    total_mwh = sum(r.energy_mwh or 0.0 for r in heat)
    unspecified_f0_mwh = sum(
        (r.energy_mwh or 0.0) for r in heat if r.fidelity_tier == "F0"
    )
    banded_mwh = total_mwh - unspecified_f0_mwh
    below_021_mwh = sum(
        (r.energy_mwh or 0.0)
        for r in heat
        if (r.source_c_max is not None and r.source_c_max <= 100.0)
        or (r.fx_high is not None and r.fx_high <= 0.215)
    )

    bands: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "streams": 0,
            "energy_mwh": 0.0,
            "ex_low": 0.0,
            "ex_high": 0.0,
            "open": False,
        }
    )
    for r in heat:
        if r.fx_high_open:
            band = f">{r.source_c_min:g} C (fx >= {r.fx_low:.2f})"
        elif r.source_c_min is not None and r.source_c_max is not None:
            band = f"{r.source_c_min:g}-{r.source_c_max:g} C (fx = {r.fx_low:.2f}-{r.fx_high:.2f})"
        else:
            band = (
                f"{r.source_c:g} C (fx = {r.fx:.3f})"
                if r.source_c is not None
                else "unspecified"
            )
        b = bands[band]
        b["streams"] += 1
        b["energy_mwh"] += r.energy_mwh or 0.0
        b["ex_low"] += (
            r.accessible_exergy_mwh_low
            if r.accessible_exergy_mwh_low is not None
            else (r.accessible_exergy_mwh or 0.0)
        )
        if r.fx_high_open:
            b["open"] = True
        else:
            b["ex_high"] += (
                r.accessible_exergy_mwh_high
                if r.accessible_exergy_mwh_high is not None
                else (r.accessible_exergy_mwh or 0.0)
            )

    band_rows = [
        {
            "temperature_band": k,
            "streams": v["streams"],
            "useful_heat_twh": round(v["energy_mwh"] / 1e6, 3),
            "share_of_useful_heat_pct": round(100.0 * v["energy_mwh"] / total_mwh, 2)
            if total_mwh
            else 0.0,
            "accessible_exergy_twh_low": round(v["ex_low"] / 1e6, 3),
            "accessible_exergy_twh_high": None
            if v["open"]
            else round(v["ex_high"] / 1e6, 3),
            "fx_high_open": v["open"],
        }
        for k, v in sorted(bands.items(), key=lambda kv: -kv[1]["energy_mwh"])
    ]

    return {
        "layer": "verified_empirical_core",
        "geo_code": geo_code,
        "source_id": "SRC-IHEU",
        "stream_count": len(heat),
        "total_useful_heat_twh": round(total_mwh / 1e6, 3),
        "unspecified_f0_twh": round(unspecified_f0_mwh / 1e6, 3),
        "unspecified_f0_share_pct": round(100.0 * unspecified_f0_mwh / total_mwh, 2)
        if total_mwh
        else 0.0,
        "temperature_banded_twh": round(banded_mwh / 1e6, 3),
        "below_fx_0_21_twh": round(below_021_mwh / 1e6, 3),
        "below_fx_0_21_share_pct": round(100.0 * below_021_mwh / total_mwh, 2)
        if total_mwh
        else 0.0,
        "below_fx_0_21_share_of_banded_pct": round(
            100.0 * below_021_mwh / banded_mwh, 2
        )
        if banded_mwh > 0.0
        else 0.0,
        "total_accessible_exergy_twh_low": round(
            sum(r["accessible_exergy_twh_low"] for r in band_rows), 3
        ),
        "has_open_upper": any(r["fx_high_open"] for r in band_rows),
        "by_temperature_band": band_rows,
    }


def render_eu_industrial_heat_markdown(summary: dict[str, Any]) -> str:
    lines = [
        f"# Verified {summary['geo_code']} Industrial Useful Heat: Energy vs. Accessible Exergy",
        "",
        "Pure Layer 1-3 thermodynamic calculation from `SRC-IHEU` (IndustryHeat-EU v1.0.0, CC-BY-4.0) at `T0 = 20.0 C`. Zero COP or operating-hour assumptions.",
        "",
        f"- **Total useful industrial heat (`{summary['geo_code']}`):** {summary['total_useful_heat_twh']:.2f} TWh_th across {summary['stream_count']} sector-band streams",
        f"- **Missing-temperature (`F0`) steam & electric heat:** {summary['unspecified_f0_twh']:.2f} TWh_th (**{summary['unspecified_f0_share_pct']:.1f}%** of total useful heat lacks a published temperature band)",
        f"- **Temperature-banded useful heat:** {summary['temperature_banded_twh']:.2f} TWh_th; of this banded heat, **{summary['below_fx_0_21_share_of_banded_pct']:.1f}%** ({summary['below_fx_0_21_twh']:.2f} TWh_th, or **{summary['below_fx_0_21_share_pct']:.1f}%** of all useful heat) sits below `fx = 0.21` (`<= 100 C`)",
        f"- **Minimum accessible exergy across all bands:** >= {summary['total_accessible_exergy_twh_low']:.2f} TWh_ex (open upper bound on `>1000 C` band)",
        "",
        "| Temperature & Quality Band | Streams | Useful Heat (TWh_th) | Share (%) | Accessible Exergy (TWh_ex) |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for r in summary["by_temperature_band"]:
        ex_str = (
            f">= {r['accessible_exergy_twh_low']:.2f}"
            if r["fx_high_open"]
            else f"{r['accessible_exergy_twh_low']:.2f}-{r['accessible_exergy_twh_high']:.2f}"
        )
        lines.append(
            f"| `{r['temperature_band']}` | {r['streams']} | {r['useful_heat_twh']:.2f} | "
            f"{r['share_of_useful_heat_pct']:.1f}% | {ex_str} |"
        )
    return "\n".join(lines) + "\n"


def _render_scenario_wedge_markdown(scenario: dict[str, Any]) -> str:
    base_md = render_wedge_markdown(scenario)
    extra = [
        "",
        "## Scenario Layer Notice & Sensitivity Ranges",
        "",
        f"- **Layer:** `{scenario['layer']}` (`{scenario['audit_status']}`)",
        "",
        "### Assumptions Table",
        "",
        "| Parameter | Baseline | Sensitivity Low | Sensitivity High | Unit | Caveat |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in scenario["assumptions_table"]:
        extra.append(
            f"| {row['parameter']} | {row['baseline_value']} | {row['sensitivity_low']} | "
            f"{row['sensitivity_high']} | {row['unit']} | {row['basis_and_caveat']} |"
        )
    extra.extend(
        [
            "",
            "### Sensitivity Cases",
            "",
            "| Case | eta_II | Hours/yr | Electricity Needed (TWh_e) | Exergy Wedge Saved (TWh) | Avoided Grid (GW) |",
            "| --- | --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for name, s in scenario["sensitivity_ranges"].items():
        extra.append(
            f"| `{name}` | {s['eta_second_law'][0]:.2f}-{s['eta_second_law'][1]:.2f} | "
            f"{s['operating_hours_per_year']:.0f} | "
            f"{s['electricity_needed_twh'][0]:.1f}-{s['electricity_needed_twh'][1]:.1f} | "
            f"{s['exergy_wedge_saved_twh'][0]:.1f}-{s['exergy_wedge_saved_twh'][1]:.1f} | "
            f"{s['avoided_grid_capacity_gw'][0]:.1f}-{s['avoided_grid_capacity_gw'][1]:.1f} |"
        )
    return base_md + "\n".join(extra) + "\n"


def write_pipeline_reports(
    validated: list[LedgerRecord],
    out: Path,
    verified_artifacts: dict[str, str],
    scenario_artifacts: dict[str, str],
) -> None:
    """Write verified core reports to out/ and modeled scenarios to out/scenarios/."""
    blind = compute_blindness_index(validated)
    blind_md = out / "exergy_blindness_index.md"
    blind_json = out / "exergy_blindness_index.json"
    blind_md.write_text(render_blindness_markdown(blind, top_n=25), encoding="utf-8")
    blind_json.write_text(json.dumps(blind, indent=2) + "\n", encoding="utf-8")
    verified_artifacts["blindness_md"] = str(blind_md)
    verified_artifacts["blindness_json"] = str(blind_json)

    has_eu27_heat = any(
        r.geo_code == "EU27" and r.stage == "useful" and r.stream_type == "heat"
        for r in validated
    )
    if has_eu27_heat:
        eu_summary = build_eu_industrial_heat_summary(validated, geo_code="EU27")
        eu_md = out / "eu_industrial_heat_energy_vs_exergy.md"
        eu_json = out / "eu_industrial_heat_energy_vs_exergy.json"
        eu_md.write_text(
            render_eu_industrial_heat_markdown(eu_summary), encoding="utf-8"
        )
        eu_json.write_text(json.dumps(eu_summary, indent=2) + "\n", encoding="utf-8")
        verified_artifacts["eu_heat_energy_vs_exergy_md"] = str(eu_md)
        verified_artifacts["eu_heat_energy_vs_exergy_json"] = str(eu_json)

        scen_dir = out / "scenarios"
        scen_dir.mkdir(parents=True, exist_ok=True)
        wedge_scen = run_wedge_scenario(
            validated,
            geo_code="EU27",
            title="SCENARIO (Unaudited): EU27 Industrial Process Heat Exergy Wedge",
        )
        w_md = scen_dir / "eu27_exergy_wedge_scenario.md"
        w_json = scen_dir / "eu27_exergy_wedge_scenario.json"
        w_md.write_text(_render_scenario_wedge_markdown(wedge_scen), encoding="utf-8")
        w_json.write_text(json.dumps(wedge_scen, indent=2) + "\n", encoding="utf-8")
        scenario_artifacts["eu27_wedge_scenario_md"] = str(w_md)
        scenario_artifacts["eu27_wedge_scenario_json"] = str(w_json)

        sym_scen = run_symbiosis_scenario()
        sym_json = scen_dir / "symbiosis_archetype_scenario.json"
        sym_json.write_text(json.dumps(sym_scen, indent=2) + "\n", encoding="utf-8")
        scenario_artifacts["symbiosis_archetype_scenario_json"] = str(sym_json)
