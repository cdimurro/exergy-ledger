"""Tests for institutional compliance bridges and Open LLM Exergy QA Benchmark v1.0."""

from __future__ import annotations

import math
from pathlib import Path

from exergy_ledger.benchmark import (
    evaluate_benchmark,
    load_benchmark,
    run_reference_solver,
)
from exergy_ledger.bridges import (
    generate_audit_roadmap,
    import_energy_star_csv,
    import_ghg_protocol_csv,
    import_iso50001_audit_csv,
    render_audit_roadmap_markdown,
)
from exergy_ledger.validation import validate_records


def _assert_zero_issues(records, *, release_mode: bool = False) -> None:
    _, report = validate_records(records, release_mode=release_mode)
    assert report.ok, f"validation errors: {report.issues}"
    assert report.failed == 0
    assert report.warned == 0, f"validation warnings: {report.issues}"
    assert len(report.issues) == 0


def test_import_energy_star_csv_validates_cleanly(tmp_path: Path) -> None:
    csv_file = tmp_path / "energy_star_export.csv"
    csv_file.write_text(
        "Property ID,Property Name,State,Year Ending,"
        "Electricity Use - Grid Purchase (kWh),Natural Gas Use (kBtu),"
        "Natural Gas Use (therms),District Steam Use (kBtu),"
        "District Chilled Water Use (kBtu),Heating Setpoint (C),"
        "Boiler Efficiency,Cooling Supply (C),Ambient Cooling (C)\n"
        "1001,Midtown Tower,NY,2024-12-31,450000,1200000,,300000,250000,65,0.82,7,30\n"
        "1002,Bayview Lab,CA,2024,320000,,8500,,,60,0.85,,\n",
        encoding="utf-8",
    )

    records = import_energy_star_csv(
        csv_file, redistributable="Y", retrieved_date="2026-01-15"
    )
    # Row 1: elec(F), ng(F), ng(U), steam(F), chw(F) = 5; Row 2: elec(F), ng(F), ng(U) = 3
    assert len(records) == 8
    _assert_zero_issues(records, release_mode=False)
    _assert_zero_issues(records, release_mode=True)

    by_id = {r.record_id: r for r in records}
    assert by_id["ES-1001-2024-ELEC-F"].fidelity_tier == "F2"
    assert by_id["ES-1001-2024-NG-F"].fidelity_tier == "F1"
    assert math.isclose(by_id["ES-1001-2024-NG-F"].fx or 0.0, 0.93, abs_tol=1e-6)
    assert by_id["ES-1001-2024-NG-F"].source_unit == "MMBtu"
    assert by_id["ES-1001-2024-NG-F"].parsed_transform_params()["raw_kbtu"] == 1200000.0
    assert by_id["ES-1002-2024-NG-F"].parsed_transform_params()["raw_therms"] == 8500.0
    assert by_id["ES-1001-2024-NG-U"].stage == "useful"
    assert by_id["ES-1001-2024-CHW-F"].stream_type == "cooling"
    assert by_id["ES-1001-2024-ELEC-F"].source_id == "SRC-USER-ENERGYSTAR"
    assert by_id["ES-1001-2024-ELEC-F"].license == "User-Supplied"


def test_import_iso50001_audit_csv_all_devices_and_roadmap(tmp_path: Path) -> None:
    csv_file = tmp_path / "iso50001_seu_audit.csv"
    csv_file.write_text(
        "facility_id,geo_code,sector_code,year,seu_name,device_type,end_use,carrier,"
        "energy_basis,final_energy_mwh,device_efficiency_or_cop,useful_temp_c,"
        "return_temp_c,cold_service_c,ambient_sink_c,applied_temp_c,distribution_eff\n"
        "PLANT-A,DEU,10-12,2024,Main Gas Boiler,boiler,process_heat,natural_gas,HHV,1000,0.88,80,,,,70,0.92\n"
        "PLANT-A,DEU,10-12,2024,Resistance Heater,electric_resistance,space_heating,electricity,NA,500,0.99,80,,,,70,0.95\n"
        "PLANT-A,DEU,10-12,2024,Industrial Heat Pump,heat_pump,process_heat,electricity,NA,300,3.2,80,60,,,,0.95\n"
        "PLANT-A,DEU,10-12,2024,Process Chiller,chiller,cooling_refrigeration,electricity,NA,400,4.5,,,7,30,,\n"
        "PLANT-A,DEU,2410,2024,Annealing Kiln,furnace_kiln,process_heat,natural_gas,LHV,800,0.65,650,,,,,\n"
        "PLANT-A,DEU,28,2024,Compressed Air Motor,electric_motor,mechanical_drive,electricity,NA,250,0.93,,,,,,\n",
        encoding="utf-8",
    )

    records = import_iso50001_audit_csv(
        csv_file, redistributable="Y", retrieved_date="2026-01-15"
    )
    # 3 rows with applied stage (3*3=9) + 3 rows with final+useful (3*2=6) = 15
    assert len(records) == 15
    _assert_zero_issues(records, release_mode=False)
    _assert_zero_issues(records, release_mode=True)

    # Verify sensible loop uses F3 and thermal.sensible.integrated.v1
    hp_useful = next(
        r for r in records if r.device_type == "heat_pump" and r.stage == "useful"
    )
    assert hp_useful.fidelity_tier == "F3"
    assert hp_useful.exergy_method_id == "thermal.sensible.integrated.v1"

    roadmap = generate_audit_roadmap(records)
    hotspots = roadmap["hotspots"]
    assert len(hotspots) == 6
    destroyed_vals = [h["exergy_destroyed_mwh"] for h in hotspots]
    assert destroyed_vals == sorted(destroyed_vals, reverse=True)

    by_name = {h["asset_label"]: i for i, h in enumerate(hotspots)}
    # Gas boiler (1000 MWh_NG) & Resistance heater (500 MWh_e) rank ahead of Heat Pump (300 MWh_e)
    assert by_name["Main Gas Boiler"] < by_name["Industrial Heat Pump"]
    assert by_name["Resistance Heater"] < by_name["Industrial Heat Pump"]
    assert (
        "heat pump"
        in hotspots[by_name["Main Gas Boiler"]]["recommended_upgrade_action"].lower()
    )
    assert (
        "heat pump"
        in hotspots[by_name["Resistance Heater"]]["recommended_upgrade_action"].lower()
    )

    md = render_audit_roadmap_markdown(roadmap)
    assert "Delivered Energy (MWh)" in md
    assert "Work Potential / Accessible Exergy (MWh_ex)" in md
    assert "Exergy Destroyed (MWh_ex)" in md
    assert "Exergy Retention (%)" in md
    assert "Recommended Upgrade Action" in md


def test_import_ghg_protocol_csv_validates_cleanly(tmp_path: Path) -> None:
    csv_file = tmp_path / "ghg_inventory.csv"
    csv_file.write_text(
        "org_id,facility_id,geo_code,year,scope,carrier,energy_basis,energy_mwh,tco2e,end_use,process_temp_c\n"
        "ACME,HQ-1,USA,2024,Scope 2,electricity,NA,1200,480.5,lighting_electronics,\n"
        "ACME,HQ-1,USA,2024,Scope 1,natural_gas,HHV,800,145.2,space_heating,\n"
        "ACME,FLEET,USA,2024,Scope 1,diesel,LHV,300,80.1,transport,\n"
        "ACME,MILL,DEU,2024,Scope 1,coal,LHV,500,170.0,process_heat,\n"
        "ACME,CAMPUS,DNK,2024,Scope 2,district_heat,NA,400,32.0,space_heating,75\n"
        "ACME,BRANCH,DNK,2024,Scope 2,district_heat,NA,150,12.0,space_heating,\n",
        encoding="utf-8",
    )

    records = import_ghg_protocol_csv(
        csv_file, redistributable="Y", retrieved_date="2026-01-15"
    )
    assert len(records) == 6
    _assert_zero_issues(records, release_mode=False)
    _assert_zero_issues(records, release_mode=True)

    ng_rec = next(r for r in records if r.carrier == "natural_gas")
    params = ng_rec.parsed_transform_params()
    assert params["tco2e"] == 145.2
    assert params["scope"] == "Scope 1"
    assert math.isclose(ng_rec.accessible_exergy_mwh or 0.0, 800.0 * 0.93, rel_tol=1e-6)

    dh_temp = next(
        r for r in records if r.carrier == "district_heat" and r.source_c == 75.0
    )
    dh_f0 = next(
        r for r in records if r.carrier == "district_heat" and r.source_c is None
    )
    assert dh_temp.fidelity_tier == "F2" and dh_temp.fx is not None
    assert dh_f0.fidelity_tier == "F0" and dh_f0.fx is None


def test_benchmark_reference_solver_vs_naive_baseline() -> None:
    bench = load_benchmark()
    cases = bench["cases"]
    assert len(cases) == 25
    categories = {c["category"] for c in cases}
    assert categories == {
        "carnot_isothermal",
        "sensible_logmean",
        "cooling_below_ambient",
        "fuel_basis_and_solar",
        "bounded_and_open_bins",
        "policy_and_trap_detection",
        "notation_verification",
    }

    # Reference physics solver must score 25/25 (100.0%)
    ref_preds = run_reference_solver(bench)
    ref_eval = evaluate_benchmark(ref_preds, bench)
    assert ref_eval["passed"] == 25
    assert ref_eval["total"] == 25
    assert ref_eval["accuracy_pct"] == 100.0

    # Naive "energy-only 1:1" baseline treats all energy as fx=1.0, accepts all notation,
    # and ignores null-preservation traps.
    naive_preds: dict[str, object] = {}
    for c in cases:
        atype = c["answer_type"]
        if atype == "float":
            naive_preds[c["id"]] = (
                c["params"]["final_mwh_e"] * c["params"]["cop"]
                if c["task"] == "heat_pump_useful_exergy"
                else 1.0
            )
        elif atype == "bool":
            naive_preds[c["id"]] = True
        elif atype == "null_required":
            naive_preds[c["id"]] = 1.0
        elif atype == "dict":
            naive_preds[c["id"]] = {k: 1.0 for k in c["expected"]}

    naive_eval = evaluate_benchmark(naive_preds, bench)
    assert naive_eval["passed"] < 10
    assert naive_eval["by_category"]["carnot_isothermal"]["passed"] == 0
    assert naive_eval["by_category"]["cooling_below_ambient"]["passed"] == 0
    assert naive_eval["by_category"]["bounded_and_open_bins"]["passed"] == 0
    assert naive_eval["by_category"]["policy_and_trap_detection"]["passed"] == 0
    assert naive_eval["by_category"]["notation_verification"]["passed"] == 2
