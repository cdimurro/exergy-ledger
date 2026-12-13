"""Companion SQLite tables are additive and never disturb Ledger layers 1-4."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from exergy_ledger.companion_models import PriceSnapshotRecord, ProjectCostRecord
from exergy_ledger.companion_storage import (
    query_companion_table,
    write_companion_tables,
)
from exergy_ledger.models import LedgerRecord
from exergy_ledger.storage import write_sqlite


def _price(price_id: str, redistributable: str) -> PriceSnapshotRecord:
    return PriceSnapshotRecord(
        price_id=price_id,
        geo_code="US-CA",
        carrier="electricity",
        original_unit="USD/kWh",
        original_price=0.105,
        price_per_input_mwh=105.0,
        effective_start="2024-01-01",
        source_id="SRC-DOE-ITAC",
        license="US-Gov-Public-Domain",
        redistributable=redistributable,
    )


def _ledger_records() -> list[LedgerRecord]:
    shared = {
        "chain_id": "REF-CHAIN-1",
        "carrier": "heat",
        "stream_type": "heat",
        "geo_code": "REF",
        "source_id": "SRC-REF-PHYSICS",
        "redistributable": "Y",
        "license": "CC0-1.0",
    }
    return [
        LedgerRecord(record_id="REF-0001", stage="useful", **shared),
        LedgerRecord(record_id="REF-0002", stage="final", **shared),
    ]


def _snapshot(db: Path) -> dict[str, object]:
    conn = sqlite3.connect(db)
    try:
        out: dict[str, object] = {
            table: sorted(conn.execute(f"SELECT * FROM {table}").fetchall(), key=str)
            for table in ("records", "sources", "chains")
        }
        out["views"] = sorted(
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")
        )
        return out
    finally:
        conn.close()


def test_companion_tables_preserve_ledger_core(tmp_path: Path) -> None:
    db = tmp_path / "ledger.sqlite"
    write_sqlite(
        _ledger_records(),
        [{"source_id": "SRC-REF-PHYSICS", "name": "ref", "redistributable": "Y"}],
        db,
    )
    before = _snapshot(db)

    counts = write_companion_tables(
        db,
        prices=[_price("P-CA-OK", "Y"), _price("P-CA-NO", "N")],
        projects=[
            ProjectCostRecord(
                project_id="PRJ-1",
                geo_code="US-CA",
                measure_code="2.4321",
                fy=2022,
                capex_usd=15000.0,
                source_id="SRC-DOE-ITAC",
                license="US-Gov-Public-Domain",
                redistributable="Y",
            )
        ],
    )
    assert counts == {
        "price_snapshots": 2,
        "service_benchmarks": 0,
        "equipment_points": 0,
        "project_costs": 1,
    }
    after = _snapshot(db)
    for table in ("records", "sources", "chains"):
        assert after[table] == before[table]
    assert set(before["views"]) <= set(after["views"])
    assert {"v_public_price_snapshots", "v_public_project_costs"} <= set(after["views"])

    assert [r["price_id"] for r in query_companion_table(db, "price_snapshots")] == [
        "P-CA-OK"
    ]
    everything = query_companion_table(db, "price_snapshots", public_only=False)
    # Same geo/carrier, so ordering falls through to the id column.
    assert [r["price_id"] for r in everything] == ["P-CA-NO", "P-CA-OK"]
    assert query_companion_table(db, "price_snapshots", geo_code="US-AK") == []

    conn = sqlite3.connect(db)
    try:
        assert (
            conn.execute("SELECT COUNT(*) FROM v_public_price_snapshots").fetchone()[0]
            == 1
        )
    finally:
        conn.close()
