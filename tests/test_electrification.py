"""Tests for Mechanism A: Exergy Wedge electrification engine and brief generator."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from exergy_ledger.electrification import (
    DEFAULT_BOILER_EFF_HHV,
    DEFAULT_SECOND_LAW_EFF_HIGH,
    DEFAULT_SECOND_LAW_EFF_LOW,
    MAX_PRACTICAL_COP,
    NATURAL_GAS_EMISSIONS_GCO2E_PER_KWH_HHV,
    analyze_electrification_wedge,
    classify_thermal_tier,
    extract_grid_intensity_map,
    summarize_wedge_by_group,
)
from exergy_ledger.models import LedgerRecord
from exergy_ledger.quality import compute_quality
from exergy_ledger.storage import read_sqlite_records
from exergy_ledger.wedge_report import (
    build_wedge_summary_payload,
    render_wedge_markdown,
    write_wedge_brief,
)

LIVE_DB = (
    Path(__file__).resolve().parents[1] / "data" / "published" / "exergy_ledger.sqlite"
)


def _heat_record(
    record_id: str,
    chain_id: str,
    *,
    geo_code: str = "DEU",
    sector_code: str = "17",
    energy_mwh: float = 1_000_000.0,
    source_c: float | None = None,
    source_c_min: float | None = None,
    source_c_max: float | None = None,
    evidence_class: str = "Bounded",
    source_label: str = "Process heat",
    source_id: str = "SRC-TEST",
) -> LedgerRecord:
    rec = LedgerRecord(
        record_id=record_id,
        chain_id=chain_id,
        stage="useful",
        geo_code=geo_code,
        sector_code=sector_code,
        period_start="2023-01-01",
        stream_type="heat",
        carrier="heat_unspecified",
        energy_value=energy_mwh,
        energy_unit="MWh",
        source_c=source_c,
        source_c_min=source_c_min,
        source_c_max=source_c_max,
        sink_c=20.0,
        exergy_method_id="thermal.carnot.constant_temperature.v1",
        evidence_class=evidence_class,
        source_id=source_id,
        source_label=source_label,
    )
    return compute_quality(rec)


def test_classify_thermal_tier_boundaries() -> None:
    assert classify_thermal_tier(80.0, None, None, False) == "heat_pump_prime"
    assert classify_thermal_tier(None, 20.0, 100.0, False) == "heat_pump_prime"
    assert classify_thermal_tier(150.0, None, None, False) == "high_temp_heat_pump"
    assert classify_thermal_tier(None, 100.0, 200.0, False) == "high_temp_heat_pump"
    assert (
        classify_thermal_tier(None, 100.0, 400.0, False) == "hybrid_mvr_thermal_battery"
    )
    assert (
        classify_thermal_tier(None, 400.0, 1000.0, False)
        == "direct_electric_furnace_molecular"
    )
    assert (
        classify_thermal_tier(None, 1000.0, None, True)
        == "direct_electric_furnace_molecular"
    )


def test_cop_bounds_capping_and_open_upper_direct_electric() -> None:
    lt100 = _heat_record("R1", "C1", source_c_min=20.0, source_c_max=100.0)
    gt1000 = _heat_record("R2", "C2", source_c_min=1000.0, source_c_max=None)
    point80 = _heat_record("R3", "C3", source_c=80.0, evidence_class="Reported")

    opps = {
        o.record_id: o for o in analyze_electrification_wedge([lt100, gt1000, point80])
    }

    # <100 C bin has fx_low == 0.0 -> capped at MAX_PRACTICAL_COP without division by zero
    o1 = opps["R1"]
    assert o1.thermal_tier == "heat_pump_prime"
    assert o1.fx_low == 0.0
    assert o1.fx_high is not None
    assert o1.carnot_cop_at_upper == pytest.approx(1.0 / o1.fx_high)
    assert o1.practical_cop_low == pytest.approx(
        DEFAULT_SECOND_LAW_EFF_LOW / o1.fx_high
    )
    assert o1.practical_cop_high == MAX_PRACTICAL_COP
    assert o1.electricity_needed_mwh_low < o1.electricity_needed_mwh_high
    assert o1.exergy_wedge_saved_mwh_low > 0.0

    # >1000 C open bin -> direct electric COP 1.0..1.0, open accessible exergy upper
    o2 = opps["R2"]
    assert o2.thermal_tier == "direct_electric_furnace_molecular"
    assert o2.fx_high_open is True
    assert o2.fx_high is None
    assert o2.carnot_cop_at_upper is None
    assert o2.accessible_exergy_mwh_high is None
    assert o2.practical_cop_low == 1.0
    assert o2.practical_cop_high == 1.0
    assert o2.resistance_electricity_avoided_mwh_low == 0.0
    assert o2.resistance_electricity_avoided_mwh_high == 0.0

    # Point 80 C -> exact interval [eta_low/fx, eta_high/fx]
    o3 = opps["R3"]
    assert o3.fx_low == o3.fx_high
    assert o3.fx_high is not None
    assert o3.practical_cop_low == pytest.approx(
        DEFAULT_SECOND_LAW_EFF_LOW / o3.fx_high
    )
    assert o3.practical_cop_high == pytest.approx(
        DEFAULT_SECOND_LAW_EFF_HIGH / o3.fx_low
    )


def test_breakeven_cop_for_emissions_exact() -> None:
    rec = _heat_record("R-GAS", "C-GAS", source_c=80.0, evidence_class="Reported")
    gas_th = (
        NATURAL_GAS_EMISSIONS_GCO2E_PER_KWH_HHV / DEFAULT_BOILER_EFF_HHV
    )  # ~214.1176

    [opp_parity] = analyze_electrification_wedge([rec], grid_intensity_override=gas_th)
    assert opp_parity.breakeven_cop_for_emissions == pytest.approx(1.0, rel=1e-9)
    assert opp_parity.grid_intensity_source == "override"
    assert opp_parity.emissions_avoided_tco2e_low is not None
    assert opp_parity.emissions_avoided_tco2e_low > 0.0

    [opp_dirty] = analyze_electrification_wedge(
        [rec], grid_intensity_override=2.0 * gas_th
    )
    assert opp_dirty.breakeven_cop_for_emissions == pytest.approx(2.0, rel=1e-9)


def test_linked_final_stage_displaced_fossil_via_chain_id() -> None:
    useful = _heat_record(
        "U1",
        "CHAIN-LINKED",
        energy_mwh=1000.0,
        source_c=80.0,
        evidence_class="Reported",
    )
    final = LedgerRecord(
        record_id="F1",
        chain_id="CHAIN-LINKED",
        stage="final",
        geo_code="DEU",
        sector_code="17",
        period_start="2023-01-01",
        stream_type="fuel",
        carrier="natural_gas",
        energy_value=1400.0,
        energy_unit="MWh",
        energy_mwh=1400.0,
        source_id="SRC-TEST",
    )
    unlinked = _heat_record(
        "U2",
        "CHAIN-UNLINKED",
        energy_mwh=1000.0,
        source_c=80.0,
        evidence_class="Reported",
    )

    opps = {
        o.record_id: o for o in analyze_electrification_wedge([final, useful, unlinked])
    }
    assert opps["U1"].displaced_fossil_final_mwh == pytest.approx(1400.0)
    assert opps["U2"].displaced_fossil_final_mwh == pytest.approx(
        1000.0 / DEFAULT_BOILER_EFF_HHV
    )
    assert opps["U1"].exergy_wedge_saved_mwh_low > opps["U2"].exergy_wedge_saved_mwh_low


def test_extract_grid_intensity_map_ember_egrid_and_eu27_weighted() -> None:
    records = [
        LedgerRecord(
            record_id="E1",
            chain_id="CE1",
            stage="secondary",
            geo_code="FRA",
            period_start="2023-01-01",
            energy_mwh=500.0,
            source_id="SRC-EMBER",
            transform_params=json.dumps({"emissions_intensity_gco2e_per_kwh": 60.0}),
        ),
        LedgerRecord(
            record_id="E2",
            chain_id="CE2",
            stage="secondary",
            geo_code="FRA",
            period_start="2024-01-01",
            energy_mwh=500.0,
            source_id="SRC-EMBER",
            transform_params=json.dumps({"emissions_intensity_gco2e_per_kwh": 50.0}),
        ),
        LedgerRecord(
            record_id="E3",
            chain_id="CE3",
            stage="secondary",
            geo_code="DEU",
            period_start="2024-01-01",
            energy_mwh=500.0,
            source_id="SRC-EMBER",
            transform_params=json.dumps({"emissions_intensity_gco2e_per_kwh": 350.0}),
        ),
        LedgerRecord(
            record_id="G1",
            chain_id="CG1",
            stage="secondary",
            geo_code="CAMX",
            period_start="2023-01-01",
            energy_mwh=200.0,
            source_id="SRC-EGRID",
            transform_params=json.dumps({"co2e_kg_per_mwh": 215.5}),
        ),
    ]
    gmap = extract_grid_intensity_map(records)
    assert gmap["FRA"] == pytest.approx(50.0)  # latest year selected
    assert gmap["DEU"] == pytest.approx(350.0)
    assert gmap["CAMX"] == pytest.approx(215.5)
    assert gmap["EU27"] == pytest.approx(
        200.0
    )  # equal 500 MWh weights -> (50 + 350) / 2


def test_summarize_wedge_and_invalid_inputs() -> None:
    r1 = _heat_record(
        "R1",
        "C1",
        geo_code="DEU",
        sector_code="17",
        source_c_min=20.0,
        source_c_max=100.0,
    )
    r2 = _heat_record(
        "R2",
        "C2",
        geo_code="FRA",
        sector_code="20",
        source_c_min=1000.0,
        source_c_max=None,
    )
    opps = analyze_electrification_wedge([r1, r2])

    by_tier = summarize_wedge_by_group(opps, group_by="thermal_tier")
    assert len(by_tier) == 2
    by_geo = summarize_wedge_by_group(opps, group_by="geo_code")
    assert {row["geo_code"] for row in by_geo} == {"DEU", "FRA"}

    with pytest.raises(ValueError):
        summarize_wedge_by_group(opps, group_by="invalid_key")
    with pytest.raises(ValueError):
        analyze_electrification_wedge([r1], operating_hours=0.0)
    with pytest.raises(ValueError):
        analyze_electrification_wedge(
            [r1], eta_second_law_low=0.6, eta_second_law_high=0.5
        )


@pytest.mark.skipif(not LIVE_DB.exists(), reason="Live SQLite database not present")
def test_live_eu27_wedge_and_brief_generation(tmp_path: Path) -> None:
    records = read_sqlite_records(LIVE_DB)
    opps = analyze_electrification_wedge(records, geo_code="EU27")
    assert len(opps) > 20

    top3 = opps[:3]
    pulp_lt100 = [
        o
        for o in top3
        if o.thermal_tier == "heat_pump_prime"
        and o.source_label
        and "pulp" in o.source_label.lower()
    ]
    assert pulp_lt100, (
        f"Expected EU27 <100 C Pulp & Paper in top 3, got {[o.source_label for o in top3]}"
    )
    lead = pulp_lt100[0]
    assert lead.exergy_wedge_saved_mwh_low > 50_000_000.0  # > 50 TWh saved
    assert lead.grid_intensity_gco2e_per_kwh is not None
    assert "EU27" in lead.grid_intensity_source

    payload = build_wedge_summary_payload(
        records, geo_code="EU27", title="EU27 Exergy Wedge Brief"
    )
    assert payload["totals"]["useful_heat_twh"] > 400.0
    assert payload["totals"]["displaced_fossil_final_twh"] > 900.0
    assert (
        payload["totals"]["exergy_wedge_saved_twh_high"]
        > payload["totals"]["exergy_wedge_saved_twh_low"]
        > 0.0
    )
    assert len(payload["top_opportunities"]) == 15

    md = render_wedge_markdown(payload)
    assert "# EU27 Exergy Wedge Brief" in md
    assert "Screening Assumptions & Caveats" in md
    assert "fx =" in md

    out_md = tmp_path / "eu27_wedge.md"
    out_json = tmp_path / "eu27_wedge.json"
    written = write_wedge_brief(LIVE_DB, out_md, output_json=out_json, geo_code="EU27")
    assert out_md.exists() and out_md.stat().st_size > 1000
    assert out_json.exists()
    loaded = json.loads(out_json.read_text(encoding="utf-8"))
    assert (
        loaded["totals"]["opportunity_count"] == written["totals"]["opportunity_count"]
    )
