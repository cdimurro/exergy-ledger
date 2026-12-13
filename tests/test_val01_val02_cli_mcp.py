"""Acceptance suite VAL-01 (units & physics), VAL-02 data parity, and CLI/MCP companion tools."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from pathlib import Path

import pytest

from exergy_ledger.accounting import compute_fuel_to_service_cost
from exergy_ledger.cli import main as cli_main
from exergy_ledger.companion_models import PriceSnapshotRecord
from exergy_ledger.companion_storage import (
    export_companion_csv,
    query_companion_table,
    write_companion_tables,
)
from exergy_ledger.mcp_server import create_mcp_server
from exergy_ledger.models import LedgerRecord
from exergy_ledger.notation import verify_ledger_notation
from exergy_ledger.quality import compute_quality
from exergy_ledger.recompute import recompute_record_t0
from exergy_ledger.storage import read_jsonl, write_jsonl
from exergy_ledger.units_adapter import convert_energy_unit
from exergy_ledger.validation import validate_records


def _base_rec(**overrides: object) -> LedgerRecord:
    rec = LedgerRecord(
        record_id="VAL01-BASE",
        chain_id="CHAIN-VAL01",
        stage="useful",
        geo_code="REF",
        geo_scheme="ISO3166-1-a3",
        sector_code="10",
        sector_scheme="ISIC4",
        end_use="process_heat",
        period_start="2024-01-01",
        period_end="2024-12-31",
        stream_type="heat",
        carrier="hot_water",
        energy_basis="NA",
        energy_value=100.0,
        energy_unit="MWh_th",
        source_c=80.0,
        sink_c=20.0,
        temperature_basis="setpoint",
        boundary_type="device_outlet",
        operating_basis="annual_average",
        exergy_method_id="thermal.carnot.constant_temperature.v1",
        fidelity_tier="F2",
        evidence_class="Derived",
        transform_id="val01_test",
        source_id="SRC-REF-PHYSICS",
        source_record_ref="val01#1",
        source_value=100.0,
        source_unit="MWh",
        license="CC0-1.0",
        redistributable="Y",
        retrieved_date="2026-01-01",
        data_quality_flag="reference_calculation",
    )
    for k, v in overrides.items():
        setattr(rec, k, v)
    return rec


def test_val01_1_energy_units_and_missing_heat_content() -> None:
    therm = convert_energy_unit(1.0, "therm")
    mmbtu = convert_energy_unit(1.0, "MMBtu_IT")
    kwh = convert_energy_unit(1000.0, "kWh")
    assert therm["ok"] and therm["value"] == pytest.approx(0.029300111, abs=1e-6)
    assert mmbtu["ok"] and mmbtu["value"] == pytest.approx(0.293071070, abs=1e-6)
    assert kwh["ok"] and kwh["value"] == pytest.approx(1.0, abs=1e-6)

    volume_gas = convert_energy_unit(100.0, "ccf")
    assert volume_gas["ok"] is False
    assert volume_gas["reason"] == "Need heat content"


def test_val01_2_case_a_prices_and_missing_efficiency_or_basis() -> None:
    gas = compute_fuel_to_service_cost(
        input_price=12.0,
        input_unit="MMBtu_IT",
        price_basis="HHV",
        target_basis="HHV",
        delivered_efficiency=0.80,
        annual_useful_mwh=4000.0,
    )
    res = compute_fuel_to_service_cost(
        input_price=0.105,
        input_unit="kWh",
        delivered_efficiency=1.0,
        annual_useful_mwh=4000.0,
    )
    hp = compute_fuel_to_service_cost(
        input_price=0.105,
        input_unit="kWh",
        cop=3.0,
        annual_useful_mwh=4000.0,
    )
    assert gas["displays"]["what_i_buy"]["display"].startswith("$40.95")
    assert res["displays"]["what_i_buy"]["display"].startswith("$105.00")
    assert hp["displays"]["what_i_buy"]["display"].startswith("$105.00")
    assert gas["displays"]["what_reaches_the_job"]["display"].startswith("$51.18")
    assert res["displays"]["what_reaches_the_job"]["display"].startswith("$105.00")
    assert hp["displays"]["what_reaches_the_job"]["display"].startswith("$35.00")

    no_eff = compute_fuel_to_service_cost(
        input_price=12.0,
        input_unit="MMBtu_IT",
        price_basis="HHV",
        target_basis="HHV",
        delivered_efficiency=None,
    )
    assert no_eff["displays"]["what_i_buy"]["display"].startswith("$40.95")
    assert no_eff["displays"]["what_reaches_the_job"]["status"] == "withheld"

    lhv_mismatch = compute_fuel_to_service_cost(
        input_price=12.0,
        input_unit="MMBtu_IT",
        price_basis="HHV",
        target_basis="LHV",
        hhv_to_lhv_ratio=None,
        delivered_efficiency=0.88,
    )
    assert lhv_mismatch["ok"] is False
    assert lhv_mismatch["missing_field"] == "hhv_to_lhv_ratio"


def test_val01_3_and_4_physics_bounds_and_t0_revision(tmp_path: Path) -> None:
    r20 = compute_quality(_base_rec(record_id="VAL01-HEAT-80C"))
    assert r20.fx == pytest.approx(60.0 / 353.15, abs=1e-6)
    r25 = recompute_record_t0(r20, sink_c=25.0)
    assert r25.fx == pytest.approx(55.0 / 353.15, abs=1e-6)
    assert r25.notation != r20.notation
    ok, _ = verify_ledger_notation(r25.notation or "")
    assert ok is True

    fuel = compute_quality(
        _base_rec(
            record_id="VAL01-FUEL-LHV",
            chain_id="CHAIN-FUEL",
            stage="primary",
            end_use=None,
            carrier="natural_gas",
            stream_type="fuel",
            energy_basis="LHV",
            energy_unit="MWh",
            source_c=None,
            sink_c=None,
            temperature_basis=None,
            boundary_type="primary_input",
            exergy_method_id="fuel.reference_factor.v1",
            fidelity_tier="F1",
        )
    )
    assert fuel.fx == pytest.approx(1.04, abs=1e-6)

    sub_row = compute_quality(
        _base_rec(
            record_id="VAL01-SUB-ROW",
            chain_id="CHAIN-SUB",
            stage="primary",
            end_use=None,
            carrier="hydro_electricity",
            stream_type="electricity",
            energy_unit="MWh_e",
            primary_equivalence_method="substitution",
            source_c=None,
            sink_c=None,
            temperature_basis=None,
            boundary_type="primary_input",
        )
    )
    assert sub_row.fx is None and sub_row.accessible_exergy_mwh is None

    f0_unknown = compute_quality(
        _base_rec(
            record_id="VAL01-F0-UNKNOWN",
            chain_id="CHAIN-F0",
            evidence_class="Reported",
            transform_id=None,
            source_c=None,
            sink_c=None,
            temperature_basis="not_stated",
            exergy_method_id="not_computed.f0.v1",
            fidelity_tier="F0",
        )
    )
    assert f0_unknown.fidelity_tier == "F0" and f0_unknown.fx is None

    open_bin = compute_quality(
        _base_rec(
            record_id="VAL01-OPEN-1000",
            chain_id="CHAIN-OPEN",
            evidence_class="Bounded",
            source_c=None,
            source_c_min=1000.0,
            source_c_max=None,
            temperature_basis="bin_bounds",
            fidelity_tier="F1",
        )
    )
    assert open_bin.fx_low is not None
    assert open_bin.fx_high is None
    assert open_bin.fx_high_open is True

    applied_only = compute_quality(
        _base_rec(
            record_id="VAL01-APPLIED-NULL-E",
            chain_id="CHAIN-APPLIED",
            stage="applied",
            end_use="space_heating",
            stream_type="heat",
            energy_value=None,
            energy_unit=None,
            energy_mwh=None,
            source_value=None,
            source_unit=None,
            source_c=None,
            sink_c=20.0,
            cold_service_c=22.0,
            ambient_sink_c=5.0,
            temperature_basis="setpoint",
            boundary_type="service_delivered",
            exergy_method_id="applied.exergy_only.v1",
            accessible_exergy_mwh=10.0,
            fidelity_tier="F2",
        )
    )
    assert applied_only.energy_mwh is None
    assert applied_only.accessible_exergy_mwh == pytest.approx(10.0)

    records = [r20, fuel, sub_row, f0_unknown, open_bin, applied_only]
    _, report = validate_records(records, release_mode=True)
    assert report.ok is True, [i.message for i in report.issues]
    jsonl_out = tmp_path / "val01.jsonl"
    write_jsonl(records, jsonl_out)
    reloaded = read_jsonl(jsonl_out)
    assert len(reloaded) == len(records)
    assert any("fx >= " in (r.notation or "") for r in reloaded)


def test_val02_2_cli_and_mcp_companion_roundtrip(tmp_path: Path, capsys) -> None:
    db_path = tmp_path / "exergy.sqlite"
    assert cli_main(["companion-build", "--db", str(db_path), "--json"]) == 0
    built = json.loads(capsys.readouterr().out)
    assert built["ok"] is True
    assert built["counts"]["equipment_points"] >= 11

    write_companion_tables(
        db_path,
        prices=[
            PriceSnapshotRecord(
                price_id="CA-OK",
                geo_code="US-CA",
                carrier="electricity",
                original_unit="USD/kWh",
                original_price=0.14,
                price_per_input_mwh=140.0,
                effective_start="2025-01-01",
                source_id="SRC-DOE-ITAC",
                license="US-Gov-Public-Domain",
                redistributable="Y",
                data_quality_flag="ok",
            ),
            PriceSnapshotRecord(
                price_id="CA-RESTRICTED",
                geo_code="US-CA",
                carrier="electricity",
                original_unit="USD/kWh",
                original_price=0.99,
                price_per_input_mwh=990.0,
                effective_start="2025-01-01",
                source_id="SRC-PRIVATE",
                license="Proprietary",
                redistributable="N",
                data_quality_flag="ok",
            ),
            PriceSnapshotRecord(
                price_id="NV-OK",
                geo_code="US-NV",
                carrier="electricity",
                original_unit="USD/kWh",
                original_price=0.10,
                price_per_input_mwh=100.0,
                effective_start="2025-01-01",
                source_id="SRC-DOE-ITAC",
                license="US-Gov-Public-Domain",
                redistributable="Y",
                data_quality_flag="ok",
            ),
        ],
    )
    ca_rows = query_companion_table(
        db_path, "price_snapshots", geo_code="US-CA", public_only=True
    )
    assert [r["price_id"] for r in ca_rows] == ["CA-OK"]
    assert "CA-OK" in export_companion_csv(ca_rows)
    assert (
        query_companion_table(
            db_path, "price_snapshots", geo_code="US-AK", public_only=True
        )
        == []
    )

    assert cli_main(["unit-convert", "--value", "1", "--unit", "therm", "--json"]) == 0
    uc = json.loads(capsys.readouterr().out)
    assert uc["conversion"]["value"] == pytest.approx(0.029300111, abs=1e-6)
    assert cli_main(["unit-convert", "--value", "10", "--unit", "ccf", "--json"]) == 1
    capsys.readouterr()

    assert (
        cli_main(
            [
                "companion-query",
                "--db",
                str(db_path),
                "--table",
                "price_snapshots",
                "--geo",
                "US-CA",
                "--json",
            ]
        )
        == 0
    )
    cq = json.loads(capsys.readouterr().out)
    assert cq["count"] == 1 and cq["rows"][0]["price_id"] == "CA-OK"

    export_web = tmp_path / "web"
    assert (
        cli_main(
            [
                "companion-export",
                "--db",
                str(db_path),
                "--web-dir",
                str(export_web),
                "--json",
            ]
        )
        == 0
    )
    exp = json.loads(capsys.readouterr().out)
    assert exp["ok"] is True and exp["counts"]["prices"] == 2
    snap = json.loads((export_web / "data" / "companion_snapshot.json").read_text())
    assert {r["price_id"] for r in snap["prices"]} == {"CA-OK", "NV-OK"}

    with contextlib.closing(sqlite3.connect(db_path)) as conn:
        views = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")
        }
        assert "v_public_price_snapshots" in views

    server = create_mcp_server(db_path=db_path)
    assert server is not None


@pytest.mark.anyio
async def test_mcp_companion_tools_in_memory(tmp_path: Path) -> None:
    Client = pytest.importorskip("mcp").Client
    db_path = tmp_path / "exergy.sqlite"
    write_companion_tables(
        db_path,
        prices=[
            PriceSnapshotRecord(
                price_id="CA-MCP-1",
                geo_code="US-CA",
                carrier="electricity",
                original_unit="USD/kWh",
                original_price=0.105,
                price_per_input_mwh=105.0,
                effective_start="2025-01-01",
                source_id="SRC-DOE-ITAC",
                license="US-Gov-Public-Domain",
                redistributable="Y",
                data_quality_flag="ok",
            ),
            PriceSnapshotRecord(
                price_id="CA-MCP-PRIV",
                geo_code="US-CA",
                carrier="electricity",
                original_unit="USD/kWh",
                original_price=0.99,
                price_per_input_mwh=990.0,
                effective_start="2025-01-01",
                source_id="SRC-PRIV",
                license="Proprietary",
                redistributable="N",
                data_quality_flag="ok",
            ),
        ],
    )
    server = create_mcp_server(db_path=db_path)
    async with Client(server, raise_exceptions=True) as client:
        pr = await client.call_tool("query_companion_prices", {"geo_code": "US-CA"})
        assert pr.structured_content["ok"] is True
        assert pr.structured_content["count"] == 1
        assert pr.structured_content["rows"][0]["price_id"] == "CA-MCP-1"

        conv = await client.call_tool(
            "convert_energy_units", {"value": 1.0, "unit": "therm"}
        )
        assert conv.structured_content["ok"] is True
        assert conv.structured_content["value"] == pytest.approx(0.029300111, abs=1e-6)

        case_b = await client.call_tool(
            "evaluate_accounting_case", {"mode": "replacement"}
        )
        assert case_b.structured_content["ok"] is True
        assert case_b.structured_content["display"]["npv"] == "$148,906.51"
        assert round(case_b.structured_content["case"]["npv"]) == 148907
