"""SQLite matching views, companion views, and symbiosis matching fields."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from exergy_ledger._sqlite_analytics_views import ANALYTICS_VIEWS
from exergy_ledger.biosphere_companion import (
    default_biosphere_stocks,
    default_restoration_benchmarks,
)
from exergy_ledger.companion_defaults import populate_open_companions
from exergy_ledger.companion_storage import (
    query_companion_table,
    write_companion_tables,
)
from exergy_ledger.materials_companion import (
    build_waste_feedstock_matches,
    default_material_streams,
)
from exergy_ledger.models import LedgerRecord
from exergy_ledger.quality import carnot_exergy_factor_c
from exergy_ledger.storage import write_sqlite
from exergy_ledger.symbiosis import (
    GAS_BOILER_EFFICIENCY,
    GAS_FUEL_FX_LHV,
    boiler_exergy_demand_mwh,
    match_waste_heat_symbiosis,
    matching_efficiency,
    reference_symbiosis_assets,
)


def _ledger_records() -> list[LedgerRecord]:
    shared = {
        "chain_id": "REF-CHAIN-1",
        "stream_type": "heat",
        "geo_code": "DEU",
        "source_id": "SRC-REF-PHYSICS",
        "redistributable": "Y",
        "license": "CC0-1.0",
        # Written records normally arrive annotated by the release gate; an
        # unannotated row (qa_status 'unchecked') is not a reconciled leaf.
        "qa_status": "pass",
    }
    return [
        LedgerRecord(
            record_id="REF-0001",
            stage="useful",
            carrier="hot_water",
            energy_value=100.0,
            energy_unit="MWh_th",
            energy_mwh=100.0,
            source_c=80.0,
            sink_c=20.0,
            exergy_method_id="thermal.carnot.constant_temperature.v1",
            **shared,
        ),
        LedgerRecord(
            record_id="REF-0002",
            stage="final",
            carrier="natural_gas",
            energy_value=50.0,
            energy_unit="MWh_LHV",
            energy_mwh=50.0,
            energy_basis="LHV",
            exergy_method_id="fuel.reference_factor.v1",
            **shared,
        ),
    ]


def test_companion_tables_and_views_never_touch_ledger_core(tmp_path: Path) -> None:
    db = tmp_path / "ledger.sqlite"
    write_sqlite(
        _ledger_records(),
        [{"source_id": "SRC-REF-PHYSICS", "redistributable": "Y"}],
        db,
    )

    def snapshot() -> dict[str, object]:
        conn = sqlite3.connect(db)
        try:
            return {
                t: conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()
                for t in ("records", "sources", "chains")
            } | {
                "v_global_reconciled": conn.execute(
                    "SELECT record_id FROM v_global_reconciled ORDER BY 1"
                ).fetchall()
            }
        finally:
            conn.close()

    before = snapshot()
    counts = populate_open_companions(db)
    assert counts["material_streams"] == len(default_material_streams())
    assert counts["waste_feedstock_matches"] == len(build_waste_feedstock_matches())
    assert counts["biosphere_stocks"] == len(default_biosphere_stocks())
    assert counts["restoration_benchmarks"] == len(default_restoration_benchmarks())
    assert snapshot() == before

    conn = sqlite3.connect(db)
    try:
        views = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")
        }
        catalog = conn.execute(
            "SELECT object_name FROM v_ledger_catalog WHERE object_name IN "
            "('v_exergy_mismatch','v_second_law_headroom')"
        ).fetchall()
        headroom = conn.execute(
            "SELECT match_id FROM v_circularity_headroom LIMIT 3"
        ).fetchall()
        floors = conn.execute(
            "SELECT restoration_id FROM v_biosphere_restoration_floors LIMIT 3"
        ).fetchall()
        interface = conn.execute(
            "SELECT geo_code, industrial_energy_mwh, stock_id "
            "FROM v_industrial_biosphere_interface"
        ).fetchall()
    finally:
        conn.close()
    assert {
        "v_circularity_headroom",
        "v_biosphere_restoration_floors",
        "v_industrial_biosphere_interface",
        "v_exergy_mismatch",
        "v_second_law_headroom",
    } <= views
    assert len(catalog) == 2
    assert len(headroom) == 3 and len(floors) == 3
    # The interface annotates energy rows, it never multiplies them.
    assert len(interface) == 1
    assert interface[0][0] == "DEU"
    assert interface[0][1] == pytest.approx(150.0)
    assert len(query_companion_table(db, "material_streams", geo_code="REF")) == len(
        default_material_streams()
    )
    assert query_companion_table(db, "material_streams", geo_code="USA") == []


def test_write_companion_tables_leaves_absent_groups_absent(tmp_path: Path) -> None:
    db = tmp_path / "ledger.sqlite"
    counts = write_companion_tables(
        db,
        material_streams=default_material_streams()[:2],
        waste_matches=build_waste_feedstock_matches(),
    )
    assert set(counts) == {
        "price_snapshots",
        "service_benchmarks",
        "equipment_points",
        "project_costs",
        "material_streams",
        "waste_feedstock_matches",
    }
    conn = sqlite3.connect(db)
    try:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        views = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")
        }
    finally:
        conn.close()
    assert "material_streams" in tables and "biosphere_stocks" not in tables
    assert "v_circularity_headroom" in views
    assert "v_biosphere_restoration_floors" not in views


def _mismatch_db(tmp_path: Path) -> Path:
    db = tmp_path / "mismatch.sqlite"
    records = [
        LedgerRecord(
            record_id="M-1",
            chain_id="C-1",
            stage="useful",
            stream_type="heat",
            carrier="district_heat",
            geo_code="NLD",
            source_id="SRC-XAI4HEAT",
            energy_value=100.0,
            energy_unit="MWh_th",
            energy_mwh=100.0,
            source_c=50.0,
            sink_c=20.0,
            fx=0.0927,
            accessible_exergy_mwh=9.27,
            exergy_method_id="thermal.carnot.constant_temperature.v1",
            redistributable="Y",
            license="CC-BY-4.0",
            qa_status="pass",
        ),
        LedgerRecord(
            record_id="M-2",
            chain_id="C-2",
            stage="final",
            stream_type="electricity",
            carrier="electricity",
            geo_code="NLD",
            source_id="SRC-EMBER",
            energy_value=40.0,
            energy_unit="MWh_e",
            energy_mwh=40.0,
            fx=1.0,
            accessible_exergy_mwh=40.0,
            exergy_method_id="electricity.work_equivalent.v1",
            redistributable="Y",
            license="CC-BY-4.0",
            qa_status="pass",
        ),
    ]
    write_sqlite(records, [], db)
    return db


def test_exergy_mismatch_and_headroom_views(tmp_path: Path) -> None:
    db = _mismatch_db(tmp_path)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in conn.execute("SELECT * FROM v_exergy_mismatch")]
        headroom = [
            dict(r) for r in conn.execute("SELECT * FROM v_second_law_headroom")
        ]
    finally:
        conn.close()
    assert [r["record_id"] for r in rows] == ["M-1"]
    row = rows[0]
    # demand_fx is the stored Layer-3 factor, not a recomputed Carnot value.
    assert row["demand_fx"] == pytest.approx(0.0927)
    assert row["implied_source_fx"] == pytest.approx(0.0927)
    # Thermal carriers imply no better source, so nothing is destroyed.
    assert row["exergy_destroyed_mwh"] == pytest.approx(0.0)
    assert row["matching_efficiency"] == pytest.approx(1.0)
    assert carnot_exergy_factor_c(50.0, 20.0) == pytest.approx(0.09284, abs=1e-4)

    # Electricity keeps fx = 1.0, so it is never a mismatch, but it is headroom-ranked.
    assert {r["entity_id"] for r in headroom} >= {"M-1", "M-2"}
    elec = next(r for r in headroom if r["entity_id"] == "M-2")
    assert elec["second_law_efficiency"] == pytest.approx(1.0)
    assert elec["exergy_destroyed_mwh"] == pytest.approx(0.0)
    low = next(r for r in headroom if r["entity_id"] == "M-1")
    assert low["second_law_efficiency"] == pytest.approx(9.27 / 100.0)
    assert low["exergy_destroyed_mwh"] == pytest.approx(100.0 - 9.27)

    # A fuel carrier implies source fx 1.04, so destruction is strictly positive:
    # 10 MWh * (1.04 - 0.30) = 7.4 MWh_ex = 7.4 * 3600 / 293.15 MJ/K.
    destroyed = 10.0 * (1.04 - 0.3)
    assert destroyed == pytest.approx(7.4)
    assert destroyed * 3600.0 / 293.15 == pytest.approx(90.874, abs=1e-3)


def test_symbiosis_matching_fields_are_gouy_stodola_consistent() -> None:
    matches = match_waste_heat_symbiosis(reference_symbiosis_assets())
    assert matches
    for m in matches:
        expected_dest = max(
            0.0, m.net_fuel_displaced_mwh * GAS_FUEL_FX_LHV - m.boost_electricity_mwh
        )
        assert m.exergy_destroyed_avoided_mwh == pytest.approx(expected_dest)
        assert m.entropy_generated_avoided_mj_per_k == pytest.approx(
            expected_dest * 3600.0 / 293.15
        )
        assert 0.0 <= m.exergy_matching_efficiency <= 1.0
        assert m.exergy_matching_efficiency == pytest.approx(
            min(1.0, m.sink_fx / max(m.source_fx, m.sink_fx))
        )
    assert boiler_exergy_demand_mwh(0.0) == 0.0
    assert boiler_exergy_demand_mwh(100.0, sink_fx=0.12) == pytest.approx(
        100.0 * GAS_FUEL_FX_LHV - 100.0 * GAS_BOILER_EFFICIENCY * 0.12
    )
    assert matching_efficiency(0.5, 0.9) == pytest.approx(1.0)
    assert matching_efficiency(0.5, 0.1) == pytest.approx(0.2)
    with pytest.raises(ValueError):
        matching_efficiency(0.0, 0.1)
    with pytest.raises(ValueError):
        matching_efficiency(0.5, -0.1)


def test_matching_views_are_registered_analytics() -> None:
    joined = "\n".join(ANALYTICS_VIEWS)
    assert "CREATE VIEW v_exergy_mismatch" in joined
    assert "CREATE VIEW v_second_law_headroom" in joined
    # The matching views are additions only: the existing analytics survive.
    assert "CREATE VIEW v_country_summary" in joined
    assert "CREATE VIEW v_grid_electricity_latest" in joined
