"""Live open-dataset ingesters, local adapters, storage round-trips, and Excel v0.2 tests."""

from __future__ import annotations

import math
from pathlib import Path

import openpyxl
import pytest

from exergy_ledger import (
    build_chain_views,
    export_excel_v02,
    filter_public_release,
    load_sources,
    read_csv,
    read_jsonl,
    read_parquet,
    read_sqlite_records,
    validate_records,
    write_csv,
    write_jsonl,
    write_parquet,
    write_sqlite,
)
from exergy_ledger.ingesters import (
    build_reference_physics_records,
    ingest_egrid_2023,
    ingest_ember_yearly,
    ingest_energy_institute_csv,
    ingest_heapo_csv,
    ingest_iea_balances_csv,
    ingest_industry_heat_eu,
    ingest_nrel_thermal_csv,
    ingest_xai4heat_csv,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = REPO_ROOT / "data" / "raw"


def test_reference_physics_exact_thermodynamics():
    recs = build_reference_physics_records()
    chains = {c.chain_id: c for c in build_chain_views(recs)}

    # Heat pump (39.3%) vs Gas boiler (12.7%) final->applied exergy retention
    hp = chains["REF-HP-ISO-80C"]
    gb = chains["REF-GAS-BOILER-80C"]
    assert math.isclose(
        hp.exergy_retained_final_to_applied or 0.0, 0.3934, abs_tol=1e-3
    )
    assert math.isclose(
        gb.exergy_retained_final_to_applied or 0.0, 0.1270, abs_tol=1e-3
    )
    assert hp.second_law_check == "OK"
    assert gb.second_law_check == "OK"

    # 10 bar g saturated steam (IAPWS-95 Tsat = 184.1303 C)
    steam = next(r for r in recs if r.record_id == "REF-0010")
    assert math.isclose(steam.source_c or 0.0, 184.1303, abs_tol=0.05)

    # Applied exergy-only separation task
    sep = next(r for r in recs if r.record_id == "REF-0020")
    assert sep.energy_value is None and sep.energy_mwh is None
    assert sep.accessible_exergy_mwh == 0.25
    assert chains["REF-SEPARATION-RO"].second_law_check == "OK"

    # Substitution guard row has no fx
    sub = next(r for r in recs if r.record_id == "REF-0021")
    assert sub.fx is None and sub.accessible_exergy_mwh is None


@pytest.mark.skipif(
    not (RAW_DIR / "industry_heat_eu_v1.0.0.zip").exists(),
    reason="raw IndustryHeat-EU zip missing",
)
def test_live_industry_heat_eu_ingester():
    recs = ingest_industry_heat_eu(RAW_DIR / "industry_heat_eu_v1.0.0.zip")
    assert len(recs) > 2000
    assert any(r.geo_code == "EU27" for r in recs)
    assert any(r.fx_high_open for r in recs)
    _, rep = validate_records(recs, release_mode=True)
    assert rep.ok, [i.to_dict() for i in rep.issues if i.severity == "error"][:10]


@pytest.mark.skipif(
    not (RAW_DIR / "epa_egrid_2023_summary_rev2.xlsx").exists(),
    reason="raw eGRID xlsx missing",
)
def test_live_egrid_2023_ingester():
    recs = ingest_egrid_2023(RAW_DIR / "epa_egrid_2023_summary_rev2.xlsx")
    assert len(recs) >= 75  # 27 subregions + USA + 50 states + DC/PR
    assert any(r.geo_code == "USA" for r in recs)
    assert any(r.geo_code == "CAMX" for r in recs)
    assert any(r.geo_code == "US-CA" for r in recs)
    _, rep = validate_records(recs, release_mode=True)
    assert rep.ok


@pytest.mark.skipif(
    not (RAW_DIR / "ember_yearly_electricity_global.csv").exists(),
    reason="raw Ember csv missing",
)
def test_live_ember_ingester():
    recs = ingest_ember_yearly(
        RAW_DIR / "ember_yearly_electricity_global.csv", years=(2023, 2024)
    )
    assert len(recs) > 600
    assert all(r.fx == 1.0 for r in recs)
    _, rep = validate_records(recs, release_mode=True)
    assert rep.ok


def test_local_telemetry_nrel_and_restricted_adapters(tmp_path: Path):
    # XAI4HEAT F3 district heating (3 valid intervals + 1 invalid row skipped)
    xai_csv = tmp_path / "xai4heat.csv"
    xai_csv.write_text(
        "datetime,t_amb,t_sup_prim,t_ret_prim,t_sup_sec,t_ret_sec,qizm\n"
        "2025-02-19T00:00:00,0.0,78.0,49.0,57.0,39.0,12.5\n"
        "2025-02-19T00:15:00,-1.0,80.0,50.0,58.0,40.0,13.1\n"
        "2025-02-19T00:45:00,-2.5,83.0,,60.0,41.0,-1.0\n",
        encoding="utf-8",
    )
    xai_recs = ingest_xai4heat_csv(xai_csv)
    assert len(xai_recs) == 4  # 2 intervals x (final + useful)
    assert all(r.fidelity_tier == "F3" for r in xai_recs)
    _, rep_xai = validate_records(xai_recs, release_mode=True)
    assert rep_xai.ok and rep_xai.warned == 0
    xai_chains = build_chain_views(xai_recs)
    assert all(c.second_law_check == "OK" for c in xai_chains)

    # HEAPO Swiss heat pump smart meter
    hp_csv = tmp_path / "heapo.csv"
    hp_csv.write_text(
        "household_id,date,electricity_kwh\nHH001,2024-01-15,18.4\n", encoding="utf-8"
    )
    hp_recs = ingest_heapo_csv(hp_csv)
    assert len(hp_recs) == 1 and hp_recs[0].fx == 1.0
    assert validate_records(hp_recs, release_mode=True)[1].ok

    # NREL 2014 county thermal bins (<100, 100-250, >1000)
    nrel_csv = tmp_path / "nrel.csv"
    nrel_csv.write_text(
        "COUNTY_FIPS,naics,Temp_C,End_use,Unit,Energy\n"
        "06037,322121,<100,Boiler,TBtu,1.2\n"
        "06037,331110,>1000,Process Heating,TBtu,3.5\n",
        encoding="utf-8",
    )
    nrel_recs = ingest_nrel_thermal_csv(nrel_csv)
    assert len(nrel_recs) == 2
    assert nrel_recs[1].fx_high_open is True
    assert validate_records(nrel_recs, release_mode=True)[1].ok

    # IEA & Energy Institute restricted adapters: forced redistributable='N' + V18 substitution guard
    iea_csv = tmp_path / "iea.csv"
    iea_csv.write_text(
        "COUNTRY,TIME,FLOW,PRODUCT,Value,UNIT\nUSA,2023,TFC,ELECTR,14000,PJ\n",
        encoding="utf-8",
    )
    iea_recs = ingest_iea_balances_csv(iea_csv)
    assert len(iea_recs) == 1 and iea_recs[0].redistributable == "N"
    assert validate_records(iea_recs, release_mode=False)[1].ok
    assert not validate_records(iea_recs, release_mode=True)[1].ok
    assert filter_public_release(iea_recs) == []

    ei_csv = tmp_path / "ei.csv"
    ei_csv.write_text(
        "ISO3,Year,Var,Value\nUSA,2023,primary_ej,94.0\nUSA,2023,elect_twh,4250.0\n",
        encoding="utf-8",
    )
    ei_recs = ingest_energy_institute_csv(ei_csv)
    assert len(ei_recs) == 2
    assert all(r.redistributable == "N" for r in ei_recs)
    sub_row = next(r for r in ei_recs if r.stage == "primary")
    assert sub_row.primary_equivalence_method == "substitution" and sub_row.fx is None
    assert validate_records(ei_recs, release_mode=False)[1].ok


def test_multi_format_storage_and_excel_v02_fixed_formulas(tmp_path: Path):
    recs, _ = validate_records(
        build_reference_physics_records(), release_mode=True, annotate=True
    )
    db_path = write_sqlite(recs, load_sources(), tmp_path / "ledger.sqlite")
    pq_path = write_parquet(recs, tmp_path / "ledger.parquet")
    csv_path = write_csv(recs, tmp_path / "ledger.csv")
    jsonl_path = write_jsonl(recs, tmp_path / "ledger.jsonl")

    assert len(read_sqlite_records(db_path)) == len(recs)
    assert len(read_parquet(pq_path)) == len(recs)
    assert len(read_csv(csv_path)) == len(recs)
    assert len(read_jsonl(jsonl_path)) == len(recs)

    # Excel v0.2 workbook fixes all 4 v0.1 bugs
    xlsx_path = export_excel_v02(recs, tmp_path / "exergy_ledger_v0.2.xlsx")
    wb = openpyxl.load_workbook(xlsx_path, data_only=False)
    assert set(wb.sheetnames) == {
        "Methodology",
        "Stages",
        "Schema",
        "Data_Template",
        "Chain_View",
        "Vocab",
        "Validation",
        "Sources",
    }
    ws_dt = wb["Data_Template"]
    headers = [ws_dt.cell(1, c).value for c in range(1, ws_dt.max_column + 1)]
    not_col = headers.index("notation") + 1
    fx_open_col = headers.index("fx_high_open") + 1
    # Check sensible [Ts, Tr, T0], cooling [Tcold, T0], open >1000 C fx >=, and substitution notation formulas
    notation_formula = str(ws_dt.cell(2, not_col).value)
    assert "[Ts = " in notation_formula
    assert "[Tcold = " in notation_formula
    assert "fx >= " in notation_formula
    assert "substitution primary equivalent" in notation_formula
    assert str(ws_dt.cell(2, fx_open_col).value).startswith("=AND(")

    # Chain_View is interval-aware (includes useful_exergy_low, useful_exergy_high, useful_open_upper)
    ws_cv = wb["Chain_View"]
    cv_headers = [ws_cv.cell(1, c).value for c in range(1, ws_cv.max_column + 1)]
    assert {
        "useful_exergy_low",
        "useful_exergy_high",
        "useful_open_upper",
        "second_law_check",
    } <= set(cv_headers)
