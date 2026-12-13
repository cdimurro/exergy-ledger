"""Live ingestion, F0 Blindness Index, and Physical State Pack validation tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from exergy_ledger.blindness import (
    compute_blindness_index,
    render_blindness_markdown,
    validate_state_pack,
)
from exergy_ledger.ingesters.doe_itac import ingest_doe_itac
from exergy_ledger.ingesters.eia_seds import ingest_eia_seds
from exergy_ledger.ingesters.eurostat import ingest_eurostat_nrg_bal
from exergy_ledger.ingesters.industry_heat_eu import ingest_industry_heat_eu
from exergy_ledger.models import LedgerRecord
from exergy_ledger.quality import compute_quality
from exergy_ledger.validation import validate_records
from exergy_ledger.vocab import load_record_schema

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = REPO_ROOT / "data" / "raw"
CONTRIB_DIR = REPO_ROOT / "contributions"


def _assert_schema_valid(records: list[LedgerRecord], *, sample_step: int = 1) -> None:
    validator = Draft202012Validator(load_record_schema())
    for rec in records[::sample_step]:
        errors = list(validator.iter_errors(rec.to_dict()))
        assert not errors, f"Schema error on {rec.record_id}: {errors[0].message}"


@pytest.mark.skipif(
    not (RAW_DIR / "eurostat_nrg_bal_c_2022_latest.csv").exists(),
    reason="Eurostat raw CSV not present",
)
def test_eurostat_live_ingestion_and_validation() -> None:
    records = ingest_eurostat_nrg_bal(
        RAW_DIR / "eurostat_nrg_bal_c_2022_latest.csv",
        retrieved_date="2026-04-01",
    )
    assert len(records) > 3500
    _, report = validate_records(records, release_mode=True)
    assert report.ok, f"Eurostat validation failed: {report.issues[:5]}"
    assert report.warned == 0, f"Eurostat warnings: {report.issues[:5]}"
    _assert_schema_valid(records, sample_step=25)

    tiers = {r.fidelity_tier for r in records}
    assert {"F0", "F1"}.issubset(tiers)
    assert any(
        r.carrier == "district_heat" and r.fidelity_tier == "F0" for r in records
    )
    assert any(
        r.stage == "primary"
        and r.primary_equivalence_method == "physical_energy_content"
        for r in records
    )


@pytest.mark.skipif(
    not (RAW_DIR / "eia_seds_use_all_btu.csv").exists(),
    reason="EIA SEDS raw CSV not present",
)
def test_eia_seds_live_ingestion_and_validation() -> None:
    records = ingest_eia_seds(
        RAW_DIR / "eia_seds_use_all_btu.csv",
        retrieved_date="2026-04-01",
    )
    assert len(records) > 1000
    _, report = validate_records(records, release_mode=True)
    assert report.ok, f"EIA SEDS validation failed: {report.issues[:5]}"
    assert report.warned == 0, f"EIA SEDS warnings: {report.issues[:5]}"
    _assert_schema_valid(records, sample_step=15)

    geos = {r.geo_code for r in records}
    assert "USA" in geos
    assert "US-CA" in geos
    assert "US-TX" in geos
    assert len(geos) == 52
    assert any(r.stream_id == "CLICB" and r.fidelity_tier == "F0" for r in records)
    assert any(r.stream_id == "NGICB" and r.fidelity_tier == "F1" for r in records)

    coal = [r for r in records if r.stream_id == "CLICB"]
    oil = [r for r in records if r.stream_id == "DFICB"]
    assert coal and oil
    assert {r.carrier for r in coal} == {"coal"}
    assert {r.carrier for r in oil} == {"diesel"}
    for rec in coal + oil:
        assert rec.energy_basis == "HHV"
        assert rec.fidelity_tier == "F0"
        assert rec.exergy_method_id == "not_computed.f0.v1"

    grain = [
        (r.geo_code, r.sector_code, r.period_start, r.carrier, r.stage) for r in records
    ]
    assert len(grain) == len(set(grain)), (
        "duplicate SEDS (geo, sector, period, carrier, stage)"
    )


@pytest.mark.skipif(
    not (RAW_DIR / "industry_heat_eu_v1.0.0.zip").exists(),
    reason="IndustryHeat-EU raw ZIP not present",
)
def test_industry_heat_eu_stream_granularity() -> None:
    records = ingest_industry_heat_eu(
        RAW_DIR / "industry_heat_eu_v1.0.0.zip", retrieved_date="2026-04-01"
    )
    assert records
    assert all(r.stream_id for r in records)
    keys = [(r.geo_code, r.stage, r.stream_id) for r in records]
    assert len(keys) == len(set(keys)), "duplicate IHEU (geo, stage, stream_id)"

    streams = {r.stream_id for r in records}
    assert "primary-steel:heat-400-1000c" in streams
    assert "secondary-steel:heat-400-1000c" in streams
    assert any(r.stage == "useful" for r in records)

    _, report = validate_records(records, release_mode=True)
    assert report.ok, f"IHEU validation failed: {report.issues[:5]}"
    assert report.warned == 0, f"IHEU warnings: {report.issues[:5]}"
    _assert_schema_valid(records, sample_step=15)


@pytest.mark.skipif(
    not (RAW_DIR / "doe_itac_database.zip").exists(),
    reason="DOE ITAC raw ZIP not present",
)
def test_doe_itac_live_ingestion_and_validation() -> None:
    records = ingest_doe_itac(
        RAW_DIR / "doe_itac_database.zip",
        min_fy=2020,
        retrieved_date="2026-04-01",
    )
    assert len(records) > 6000
    _, report = validate_records(records, release_mode=True)
    assert report.ok, f"DOE ITAC validation failed: {report.issues[:5]}"
    assert report.warned == 0, f"DOE ITAC warnings: {report.issues[:5]}"
    _assert_schema_valid(records, sample_step=50)

    assert any(
        r.stream_id == "electricity" and r.fidelity_tier == "F2" for r in records
    )
    assert any(
        r.stream_id == "natural_gas" and r.fidelity_tier == "F2" for r in records
    )
    assert any(
        r.stream_id == "other_fuels" and r.fidelity_tier == "F0" for r in records
    )

    undeduped = ingest_doe_itac(
        RAW_DIR / "doe_itac_database.zip",
        min_fy=2020,
        retrieved_date="2026-04-01",
        deduplicate_assessments=False,
    )
    assert len(undeduped) > len(records)
    assert _duplicate_assessment_groups(records) == 0
    assert _duplicate_assessment_groups(undeduped) == 6


def _duplicate_assessment_groups(records: list[LedgerRecord]) -> int:
    """Count groups of distinct assessment IDs sharing one full multi-stream signature."""
    streams: dict[tuple, list[tuple[str | None, float | None]]] = {}
    for rec in records:
        params = json.loads(rec.transform_params or "{}")
        key = (rec.geo_code, rec.sector_code, params["fy"], params["assessment_id"])
        streams.setdefault(key, []).append((rec.stream_id, rec.energy_value))

    signature_ids: dict[tuple, set[str]] = {}
    for (geo, sector, fy, assess_id), entries in streams.items():
        signature = (geo, sector, fy, tuple(sorted(entries)))
        signature_ids.setdefault(signature, set()).add(assess_id)
    return sum(1 for ids in signature_ids.values() if len(ids) > 1)


def test_blindness_index_and_markdown_rendering() -> None:
    f1_elec = compute_quality(
        LedgerRecord(
            record_id="T-ELEC-1",
            chain_id="C-1",
            stage="final",
            geo_code="DEU",
            sector_code="C",
            period_start="2024-01-01",
            period_end="2024-12-31",
            stream_type="electricity",
            carrier="electricity",
            energy_basis="NA",
            energy_value=300.0,
            energy_unit="MWh_e",
            exergy_method_id="electricity.work_equivalent.v1",
            fidelity_tier="F1",
            source_id="SRC-TEST",
            source_record_ref="test#1",
            source_value=300.0,
            source_unit="MWh",
            license="CC0-1.0",
            redistributable="Y",
            retrieved_date="2026-04-01",
        )
    )
    f0_heat = compute_quality(
        LedgerRecord(
            record_id="T-HEAT-1",
            chain_id="C-2",
            stage="final",
            geo_code="DEU",
            sector_code="RESIDENTIAL",
            period_start="2024-01-01",
            period_end="2024-12-31",
            stream_type="heat",
            carrier="district_heat",
            energy_basis="NA",
            energy_value=100.0,
            energy_unit="MWh_th",
            temperature_basis="not_stated",
            exergy_method_id="not_computed.f0.v1",
            fidelity_tier="F0",
            source_id="SRC-EUROSTAT",
            source_record_ref="test#2",
            source_value=100.0,
            source_unit="MWh",
            license="CC-BY-4.0",
            redistributable="Y",
            retrieved_date="2026-04-01",
        )
    )
    ref_calc = compute_quality(
        LedgerRecord(
            record_id="T-REF-1",
            chain_id="C-3",
            stage="final",
            geo_code="REF",
            geo_scheme="reference",
            sector_code="REF",
            sector_scheme="custom",
            period_start="2024-01-01",
            period_end="2024-12-31",
            stream_type="heat",
            carrier="heat_unspecified",
            energy_basis="NA",
            energy_value=9999.0,
            energy_unit="MWh_th",
            temperature_basis="not_stated",
            exergy_method_id="not_computed.f0.v1",
            fidelity_tier="F0",
            source_id="SRC-REF-PHYSICS",
            source_record_ref="ref#1",
            source_value=9999.0,
            source_unit="MWh",
            license="CC0-1.0",
            redistributable="Y",
            retrieved_date="2026-04-01",
            data_quality_flag="reference_calculation",
        )
    )

    idx = compute_blindness_index([f1_elec, f0_heat, ref_calc])
    assert idx["total_empirical_records"] == 2
    assert idx["blind_record_count"] == 1
    assert idx["total_empirical_energy_mwh"] == pytest.approx(400.0)
    assert idx["blind_energy_mwh"] == pytest.approx(100.0)
    assert idx["blind_share_pct"] == pytest.approx(25.0)
    assert len(idx["bounty_board"]) == 1
    top = idx["bounty_board"][0]
    assert top["carrier"] == "district_heat"
    assert "source_c" in top["missing_state_fields"]
    assert top["recommended_upgrade_tier"] == "F2"

    md = render_blindness_markdown(idx)
    assert "Exergy Blindness Index" in md
    assert "district_heat" in md
    assert "25.00%" in md


def test_example_state_pack_passes_validation() -> None:
    result = validate_state_pack(CONTRIB_DIR / "example_state_pack.json")
    assert result["ok"] is True, f"Example pack failed: {result}"
    assert result["record_count"] == 2
    assert result["schema_errors"] == []
    assert result["record_schema_errors"] == []
    assert result["validation"]["error_count"] == 0
    assert result["validation"]["warning_count"] == 0


def test_non_redistributable_state_pack_rejected(tmp_path: Path) -> None:
    raw = json.loads(
        (CONTRIB_DIR / "example_state_pack.json").read_text(encoding="utf-8")
    )
    raw["pack_id"] = "contrib-proprietary-rejected"
    raw["redistributable"] = "N"
    raw["records"][0]["redistributable"] = "N"
    bad_path = tmp_path / "bad_pack.json"
    bad_path.write_text(json.dumps(raw), encoding="utf-8")

    result = validate_state_pack(bad_path)
    assert result["ok"] is False
    assert any("redistributable" in err for err in result["schema_errors"])
    v_issues = result["validation"]["issues"]
    assert any(iss["rule_id"] == "V14" for iss in v_issues)
