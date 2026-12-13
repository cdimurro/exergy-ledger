"""Companion open-data ingesters, filtering, and additive storage."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from exergy_ledger.companion_models import (
    PriceSnapshotRecord,
    filter_public_companion,
    filter_rows,
)
from exergy_ledger.companion_storage import export_companion_csv
from exergy_ledger.ingesters.companion_itac import (
    MWH_PER_MMBTU_IT,
    ingest_itac_projects,
    ingest_itac_tariffs,
)
from exergy_ledger.ingesters.hplib_heat_pumps import (
    build_reference_companion_records,
    evaluate_hplib_cop,
    ingest_hplib_csv,
)

RAW = Path(__file__).resolve().parents[1] / "data" / "raw"
ITAC_ZIP = RAW / "doe_itac_database.zip"
HPLIB_CSV = Path(
    "C:/Users/Chris/Projects/exergy-analyst/corpus/raw/heat_pump_specs/hplib_database.csv"
)

ASSESS_HEADER = (
    "ID",
    "FY",
    "NAICS",
    "STATE",
    "EC_plant_cost",
    "EC_plant_usage",
    "ED_plant_cost",
    "ED_plant_usage",
    "E2_plant_cost",
    "E2_plant_usage",
)
ASSESS_ROWS = (
    ("CA0001", 2022, 311511, "CA", 1000, 10000, 120, 600, 293.0710701722, 1),
    ("NV0002", 2019, 311513, "NV", 500, 10000, None, None, None, None),
)
RECC_HEADER = (
    "SUPERID",
    "ID",
    "ARC2",
    "IMPSTATUS",
    "IMPCOST",
    "PSOURCCODE",
    "PCONSERVED",
    "PSAVED",
    "REBATE",
    "INCREMNTAL",
    "FY",
    "IC_CAPITAL",
    "PAYBACK",
)
RECC_ROWS = (
    (
        "CA000101",
        "CA0001",
        2.4321,
        "I",
        15000,
        "EC",
        7034,
        663,
        "N",
        "N",
        2022,
        12000,
        4.5,
    ),
    (
        "CA000102",
        "CA0001",
        2.7142,
        "N",
        1890,
        "E2",
        200,
        180,
        "Y",
        "Y",
        2022,
        None,
        1.5,
    ),
    ("NV000201", "NV0002", 2.1111, "I", 900, "EC", 100, 10, "N", "N", 2019, None, 2.0),
)


def _write_workbook(path: Path, *, zip_it: bool = False) -> Path:
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    assess = wb.active
    assess.title = "ASSESS"
    assess.append(ASSESS_HEADER)
    for row in ASSESS_ROWS:
        assess.append(row)
    recc = wb.create_sheet("RECC")
    recc.append(RECC_HEADER)
    for row in RECC_ROWS:
        recc.append(row)
    xlsx = path.with_suffix(".xlsx")
    wb.save(xlsx)
    wb.close()
    if not zip_it:
        return xlsx
    archive = path.with_suffix(".zip")
    with zipfile.ZipFile(archive, "w") as zf:
        zf.write(xlsx, arcname="ITAC_Database_fixture.xlsx")
    return archive


def _hplib_csv(path: Path) -> Path:
    header = (
        "Manufacturer;Model;Type;Refrigerant;Mass of Refrigerant [kg];"
        "Max. water heating temperature [°C];Rated Power low T [kW];SCOP;COP_ref;"
        "p1_COP;p2_COP;p3_COP;p4_COP"
    )
    good = 'Fixture Co;Fixture HP;Outdoor Air/Water;R290;"0,450 kg";60;7,5;4,25;3,10;0,1;0,05;2,0;0,01'
    no_fit = 'Fixture Co;Fixture NoFit;Outdoor Air/Water;R290;"0,300 kg";45;4,0;;;'
    path.write_text(f"{header}\n{good}\n{no_fit}\n", encoding="utf-8")
    return path


def _price(price_id: str, geo: str, redistributable: str, **kw) -> PriceSnapshotRecord:
    return PriceSnapshotRecord(
        price_id=price_id,
        geo_code=geo,
        place_label=kw.pop("place_label", f"Place {geo}"),
        carrier=kw.pop("carrier", "electricity"),
        original_unit="USD/kWh",
        original_price=0.105,
        price_per_input_mwh=105.0,
        effective_start=kw.pop("effective_start", "2024-01-01"),
        source_id="SRC-DOE-ITAC",
        source_record_ref=f"fixture#ASSESS:row={price_id}",
        license="US-Gov-Public-Domain",
        redistributable=redistributable,
        **kw,
    )


def test_itac_fixture_workbook_tariffs_and_projects(tmp_path: Path) -> None:
    archive = _write_workbook(tmp_path / "itac_fixture", zip_it=True)
    prices = ingest_itac_tariffs(archive, min_fy=2020)
    by_id = {p.price_id: p for p in prices}
    assert set(by_id) == {"ITAC-P-2022-CA0001-EC", "ITAC-P-2022-CA0001-E2"}
    ec = by_id["ITAC-P-2022-CA0001-EC"]
    assert ec.price_per_input_mwh == pytest.approx(100.0)
    assert ec.original_price == pytest.approx(0.1)
    assert ec.demand_charge_per_kw_month == pytest.approx(120 / 600 / 12)
    assert ec.notes == "facility_annual_implied_demand_ratio"
    assert ec.source_record_ref == "itac_fixture.zip#ASSESS:row=2"
    assert (ec.geo_code, ec.redistributable, ec.license) == (
        "US-CA",
        "Y",
        "US-Gov-Public-Domain",
    )
    gas = by_id["ITAC-P-2022-CA0001-E2"]
    assert gas.price_per_input_mwh == pytest.approx(293.0710701722 / MWH_PER_MMBTU_IT)
    assert gas.price_per_input_mwh == pytest.approx(1000.0)

    projects = ingest_itac_projects(archive, min_fy=2018)
    assert [p.project_id for p in projects] == [
        "ITAC-PRJ-CA000101",
        "ITAC-PRJ-CA000102",
    ]
    first = projects[0]
    assert (first.capex_usd, first.annual_savings_usd) == (15000.0, 663.0)
    assert first.energy_saved_mwh == pytest.approx(7.034)
    assert first.measure_category == "hvac_cooling"
    assert first.imp_status == "implemented"
    assert first.source_record_ref == "itac_fixture.zip#RECC:row=2;SUPERID=CA000101"
    assert first.geo_code == "US-CA" and first.naics == "311511"
    assert projects[1].energy_saved_mwh == pytest.approx(200 * MWH_PER_MMBTU_IT)


@pytest.mark.skipif(not ITAC_ZIP.exists(), reason="DOE ITAC database not present")
def test_itac_real_database_matches_workbook_rows() -> None:
    openpyxl = pytest.importorskip("openpyxl")
    prices = ingest_itac_tariffs(ITAC_ZIP, limit=3)
    projects = ingest_itac_projects(ITAC_ZIP, limit=3)
    assert len(prices) == 3 and len(projects) == 3
    for row in prices:
        assert row.redistributable == "Y" and row.source_id == "SRC-DOE-ITAC"
        assert row.source_record_ref.startswith("doe_itac_database.zip#ASSESS:row=")
        assert row.geo_code.startswith("US-")
    for row in projects:
        assert row.redistributable == "Y" and row.project_id.startswith("ITAC-PRJ-")
        assert (
            "#RECC:row=" in row.source_record_ref
            and "SUPERID=" in row.source_record_ref
        )

    # Independent oracle: re-read the workbook row the locator points at.
    with zipfile.ZipFile(ITAC_ZIP) as zf:
        name = next(n for n in zf.namelist() if n.lower().endswith(".xlsx"))
        with zf.open(name) as fh:
            wb = openpyxl.load_workbook(fh, read_only=True, data_only=True)
            rows = list(wb["ASSESS"].iter_rows(values_only=True))
            wb.close()
    header = [str(c).strip() for c in rows[0]]
    col = {n: i for i, n in enumerate(header)}
    ref = prices[0].source_record_ref
    raw = rows[int(ref.split("row=")[1]) - 1]
    for rec in [p for p in prices if p.source_record_ref == ref]:
        if rec.carrier == "electricity":
            expected = (raw[col["EC_plant_cost"]] / raw[col["EC_plant_usage"]]) / 0.001
        else:
            expected = (
                raw[col["E2_plant_cost"]] / raw[col["E2_plant_usage"]]
            ) / MWH_PER_MMBTU_IT
        assert rec.price_per_input_mwh == pytest.approx(expected, rel=1e-12)


def test_hplib_defaults_restricted_and_guards_domain(tmp_path: Path) -> None:
    csv_path = _hplib_csv(tmp_path / "hplib_database.csv")
    rows = ingest_hplib_csv(csv_path)
    assert [r.redistributable for r in rows] == ["N", "N"]
    assert rows[0].license == "License-Unverified-KEYMARK"
    assert rows[0].max_supply_c == pytest.approx(60.0)
    assert rows[0].rated_thermal_kw == pytest.approx(7.5)
    assert rows[0].scop == pytest.approx(4.25)
    assert json.loads(rows[0].regression_json or "{}") == {
        "p1_COP": 0.1,
        "p2_COP": 0.05,
        "p3_COP": 2.0,
        "p4_COP": 0.01,
    }
    assert rows[0].data_quality_flag == "ok"
    assert rows[1].data_quality_flag == "no_regression"
    assert filter_public_companion(rows) == []

    in_domain = evaluate_hplib_cop(rows[0], source_c=10.0, sink_c=45.0)
    assert in_domain["status"] == "ok"
    assert in_domain["cop"] == pytest.approx(0.1 * 10 + 0.05 * 45 + 2.0)
    beyond = evaluate_hplib_cop(rows[0], source_c=10.0, sink_c=65.0)
    assert beyond["status"] == "out_of_domain" and beyond["cop"] is None
    inverted = evaluate_hplib_cop(rows[0], source_c=50.0, sink_c=40.0)
    assert inverted["status"] == "out_of_domain"
    assert (
        evaluate_hplib_cop(rows[1], source_c=10.0, sink_c=30.0)["status"]
        == "no_regression"
    )


@pytest.mark.skipif(not HPLIB_CSV.exists(), reason="hplib corpus not present")
def test_hplib_corpus_stays_restricted() -> None:
    rows = ingest_hplib_csv(HPLIB_CSV, max_rows=25)
    assert rows and all(r.redistributable == "N" for r in rows)
    assert filter_public_companion(rows) == []


def test_reference_companion_records_are_public() -> None:
    built = build_reference_companion_records()
    maps = {r.equipment_type for r in built["equipment"]}
    assert {"flue_gas_economizer", "air_to_water", "water_to_water"} <= maps
    assert all(r.redistributable == "Y" for r in built["equipment"])
    assert all(
        r.data_quality_flag in {"reference_calculation", "example"}
        for r in built["services"]
    )


def test_val_02_2_public_filtering_and_export() -> None:
    permitted_ca = _price("P-CA-OK", "US-CA", "Y")
    restricted_ca = _price("P-CA-RESTRICTED", "US-CA", "N")
    permitted_nv = _price("P-NV-OK", "US-NV", "Y")
    fixture = [permitted_ca, restricted_ca, permitted_nv]

    public = filter_public_companion(fixture)
    ca = filter_rows(public, geo_code="US-CA")
    assert [r.price_id for r in ca] == ["P-CA-OK"]
    assert filter_rows(public, geo_code="US-AK") == []
    assert [r.price_id for r in filter_rows(fixture, geo_code="US-CA")] == [
        "P-CA-OK",
        "P-CA-RESTRICTED",
    ]
    csv_text = export_companion_csv([r.to_row() for r in ca])
    assert "P-CA-OK" in csv_text and "P-CA-RESTRICTED" not in csv_text
    with pytest.raises(ValueError):
        export_companion_csv([restricted_ca.to_row()])

    injected = _price("P-INJECT", "US-CA", "Y", place_label="=HYPERLINK(1)")
    assert "'=HYPERLINK(1)" in export_companion_csv([injected.to_row()])
