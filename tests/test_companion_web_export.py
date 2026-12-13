"""Public companion snapshot: release gates, separation and web export."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from exergy_ledger.companion_export import (
    JS_ASSIGNMENT,
    SNAPSHOT_JS,
    SNAPSHOT_JSON,
    build_companion_snapshot,
    export_companion_bundle,
)
from exergy_ledger.companion_models import (
    EquipmentPointRecord,
    PriceSnapshotRecord,
    ProjectCostRecord,
    ServiceBenchmarkRecord,
)
from exergy_ledger.companion_storage import write_companion_tables
from exergy_ledger.models import LedgerRecord
from exergy_ledger.storage import write_sqlite

WEB_DATA = Path(__file__).resolve().parents[1] / "web" / "data"
_ROW_IDS = (
    "id",
    "asset_id",
    "record_id",
    "chain_id",
    "price_id",
    "service_id",
    "equipment_id",
    "project_id",
)


def _price(
    price_id: str, redistributable: str = "Y", quality: str = "ok"
) -> PriceSnapshotRecord:
    return PriceSnapshotRecord(
        price_id=price_id,
        geo_code="US-CA",
        carrier="electricity",
        price_per_input_mwh=105.0,
        effective_start="2024-01-01",
        source_id="SRC-DOE-ITAC",
        redistributable=redistributable,
        data_quality_flag=quality,
    )


def _project(
    project_id: str, redistributable: str = "Y", quality: str = "ok"
) -> ProjectCostRecord:
    return ProjectCostRecord(
        project_id=project_id,
        geo_code="US-CA",
        measure_code="2.4321",
        fy=2022,
        capex_usd=15000.0,
        source_id="SRC-DOE-ITAC",
        redistributable=redistributable,
        data_quality_flag=quality,
    )


def _equipment(
    equipment_id: str, redistributable: str = "Y", quality: str = "ok"
) -> EquipmentPointRecord:
    return EquipmentPointRecord(
        equipment_id=equipment_id,
        model="Fixture HP",
        source_id="SRC-REF-PHYSICS",
        redistributable=redistributable,
        data_quality_flag=quality,
    )


def _service(
    service_id: str, redistributable: str = "Y", quality: str = "ok"
) -> ServiceBenchmarkRecord:
    return ServiceBenchmarkRecord(
        service_id=service_id,
        job_label="Fixture duty",
        cop=3.0,
        source_id="SRC-REF-PHYSICS",
        redistributable=redistributable,
        data_quality_flag=quality,
    )


def _heat(record_id: str, redistributable: str = "Y", quality: str = "ok") -> dict:
    return {
        "record_id": record_id,
        "chain_id": f"CHAIN-{record_id}",
        "stream_type": "heat",
        "geo_code": "US-CA",
        "carrier": "heat",
        "source_id": "SRC-REF-PHYSICS",
        "redistributable": redistributable,
        "data_quality_flag": quality,
    }


def _ids(rows: list[dict]) -> set[str]:
    return {next(str(r[k]) for k in _ROW_IDS if r.get(k)) for r in rows}


def _assert_clean(rows: list[dict]) -> None:
    for row in rows:
        assert row.get("redistributable") == "Y"
        assert row.get("data_quality_flag") != "example"
        assert not any(str(row.get(k) or "").startswith("SYMB-") for k in _ROW_IDS)


def _assert_illustrative(rows: list[dict]) -> None:
    for row in rows:
        assert row.get("redistributable") == "Y"
        assert row.get("data_quality_flag") == "example"
        assert not any(str(row.get(k) or "").startswith("SYMB-") for k in _ROW_IDS)


def test_release_gates_exclude_restricted_example_and_synthetic() -> None:
    snapshot = build_companion_snapshot(
        prices=[_price("P-OK"), _price("P-NO", "N"), _price("P-EX", "Y", "example")],
        services=[
            _service("S-OK"),
            _service("S-NO", "N"),
            _service("S-EX", "Y", "example"),
        ],
        equipment=[
            _equipment("E-OK"),
            _equipment("E-NO", "N"),
            _equipment("E-EX", "Y", "example"),
        ],
        projects=[
            _project("PRJ-OK"),
            _project("PRJ-NO", "N"),
            _project("PRJ-EX", "Y", "example"),
        ],
        available_heat=[
            _heat("AH-OK"),
            _heat("SYMB-0001"),
            _heat("AH-NO", "N"),
            _heat("AH-EX", "Y", "example"),
        ],
    )
    assert _ids(snapshot["prices"]) == {"P-OK"}
    assert _ids(snapshot["services"]) == {"S-OK"}
    assert _ids(snapshot["equipment"]) == {"E-OK"}
    assert _ids(snapshot["projects"]) == {"PRJ-OK"}
    assert _ids(snapshot["available_heat"]) == {"AH-OK"}
    for tab in ("prices", "services", "equipment", "projects", "available_heat"):
        _assert_clean(snapshot[tab])
    assert snapshot["meta"]["spec_version"] == "0.2"
    assert snapshot["meta"]["counts"]["prices"] == 1
    assert snapshot["meta"]["facets"]["source_id"] == [
        "SRC-DOE-ITAC",
        "SRC-REF-PHYSICS",
    ]
    assert snapshot["meta"]["facets"]["geo_code"] == ["US-CA"]


def test_illustrative_examples_stay_separate_from_services() -> None:
    snapshot = build_companion_snapshot(
        services=[
            _service("S-OK"),
            _service("S-EX-A", "Y", "example"),
            _service("S-EX-N", "N", "example"),
        ],
    )
    assert _ids(snapshot["services"]) == {"S-OK"}
    assert _ids(snapshot["illustrative_examples"]) == {"S-EX-A"}
    assert snapshot["meta"]["counts"]["illustrative_examples"] == 1


def test_row_limit_is_applied_per_tab() -> None:
    snapshot = build_companion_snapshot(
        prices=[_price(f"P-{i:02d}") for i in range(5)],
        max_rows_per_tab=3,
    )
    assert [r["price_id"] for r in snapshot["prices"]] == ["P-00", "P-01", "P-02"]


def test_export_writes_json_and_js(tmp_path: Path) -> None:
    snapshot = export_companion_bundle(tmp_path / "web", raw_dir=tmp_path / "absent")
    data_dir = tmp_path / "web" / "data"
    payload = json.loads((data_dir / SNAPSHOT_JSON).read_text(encoding="utf-8"))
    assert payload == snapshot
    js_text = (data_dir / SNAPSHOT_JS).read_text(encoding="utf-8")
    assert js_text.startswith(JS_ASSIGNMENT) and js_text.endswith(";\n")
    assert json.loads(js_text[len(JS_ASSIGNMENT) : -2]) == snapshot
    assert snapshot["prices"] == [] and snapshot["projects"] == []
    assert snapshot["equipment"] and snapshot["services"]
    assert snapshot["illustrative_examples"]
    _assert_clean(snapshot["equipment"])


def test_export_from_db_applies_gates(tmp_path: Path) -> None:
    db = tmp_path / "ledger.sqlite"
    shared = {
        "chain_id": "CHAIN-1",
        "carrier": "heat",
        "stream_type": "heat",
        "geo_code": "US-CA",
        "source_id": "SRC-REF-PHYSICS",
        "redistributable": "Y",
        "license": "CC0-1.0",
    }
    write_sqlite(
        [
            LedgerRecord(record_id="REF-0001", stage="useful", **shared),
            LedgerRecord(record_id="SYMB-0001", stage="useful", **shared),
        ],
        [{"source_id": "SRC-REF-PHYSICS", "name": "ref", "redistributable": "Y"}],
        db,
    )
    write_companion_tables(
        db,
        prices=[_price("P-OK"), _price("P-NO", "N")],
        projects=[_project("PRJ-OK"), _project("PRJ-EX", "Y", "example")],
    )
    snapshot = export_companion_bundle(tmp_path / "web", db_path=db)
    assert _ids(snapshot["prices"]) == {"P-OK"}
    assert _ids(snapshot["projects"]) == {"PRJ-OK"}
    assert _ids(snapshot["available_heat"]) == {"REF-0001"}
    assert (tmp_path / "web" / "data" / SNAPSHOT_JSON).exists()


@pytest.mark.skipif(
    not (WEB_DATA / SNAPSHOT_JSON).exists(), reason="snapshot not generated"
)
def test_real_web_snapshot_is_public_and_clean() -> None:
    snapshot = json.loads((WEB_DATA / SNAPSHOT_JSON).read_text(encoding="utf-8"))
    for tab in ("prices", "projects", "equipment"):
        assert snapshot[tab], f"{tab} is empty in the published snapshot"
        _assert_clean(snapshot[tab])
    for tab in ("services", "available_heat"):
        _assert_clean(snapshot[tab])
    assert any(
        (r.get("fx") is not None or r.get("fx_low") is not None)
        and (r.get("source_c") is not None or r.get("source_c_min") is not None)
        for r in snapshot["available_heat"]
    )
    _assert_illustrative(snapshot["illustrative_examples"])
    assert {"US-CA", "US-TX", "US-NY"} <= set(snapshot["meta"]["facets"]["geo_code"])
    assert "SRC-FZJ-HPLIB" not in snapshot["meta"]["facets"]["source_id"]
    assert all(r["source_id"] != "SRC-FZJ-HPLIB" for r in snapshot["equipment"])
