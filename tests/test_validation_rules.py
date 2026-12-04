"""Comprehensive tests covering all 18 validation rules (V01 through V18) and JSON Schema."""

from __future__ import annotations

import json
from dataclasses import replace

import jsonschema

from exergy_ledger import (
    LedgerRecord,
    compute_quality,
    filter_public_release,
    load_record_schema,
    load_sources,
    validate_records,
)
from exergy_ledger.ingesters import build_reference_physics_records


def _ok_record(**overrides) -> LedgerRecord:
    base = LedgerRecord(
        record_id="TEST-0001",
        chain_id="CHAIN-TEST-1",
        stage="useful",
        geo_code="DEU",
        geo_scheme="ISO3166-1-a3",
        sector_code="17",
        sector_scheme="ISIC4",
        end_use="process_heat",
        period_start="2024-01-01",
        period_end="2024-12-31",
        stream_type="heat",
        carrier="hot_water",
        energy_basis="NA",
        device_type="boiler",
        energy_value=10.0,
        energy_unit="MWh_th",
        source_c=80.0,
        sink_c=20.0,
        temperature_basis="setpoint",
        boundary_type="device_outlet",
        operating_basis="annual_average",
        exergy_method_id="thermal.carnot.constant_temperature.v1",
        fidelity_tier="F2",
        evidence_class="Reported",
        source_id="SRC-TEST",
        source_record_ref="test#1",
        source_value=10.0,
        source_unit="MWh",
        license="CC-BY-4.0",
        redistributable="Y",
        retrieved_date="2026-01-01",
        data_quality_flag="ok",
    )
    for k, v in overrides.items():
        setattr(base, k, v)
    return compute_quality(base)


def _rule_ids(records: list[LedgerRecord], *, release_mode: bool = False) -> set[str]:
    _, rep = validate_records(records, release_mode=release_mode)
    return {i.rule_id for i in rep.issues}


def test_v01_v02_v03_v04_structural_rules():
    # V01: blank required field & missing end_use at useful
    r1 = replace(_ok_record(), end_use=None)
    assert "V01" in _rule_ids([r1])

    # V02: invalid stage_order
    r2 = replace(_ok_record(), stage_order=2)
    assert "V02" in _rule_ids([r2])

    # V03: duplicate record_id and duplicate grain
    a = _ok_record(record_id="DUP-1")
    b = _ok_record(record_id="DUP-2")  # same (chain_id, stage, stream_id)
    assert "V03" in _rule_ids([a, b])

    # V04: inconsistent geo_code across chain
    c1 = _ok_record(
        record_id="C1", stage="final", end_use="process_heat", geo_code="DEU"
    )
    c2 = _ok_record(
        record_id="C2", stage="useful", end_use="process_heat", geo_code="FRA"
    )
    assert "V04" in _rule_ids([c1, c2])


def test_v05_v06_v07_v08_v09_v10_v11_rules():
    # V05: electricity without _e suffix
    r_elec = replace(
        _ok_record(
            stream_type="electricity",
            carrier="electricity",
            exergy_method_id="electricity.work_equivalent.v1",
        ),
        energy_unit="MWh_th",
    )
    assert "V05" in _rule_ids([r_elec])

    # V06: Reported row source_value disagrees with energy_mwh
    r_rep = replace(_ok_record(), source_value=999.0)
    assert "V06" in _rule_ids([r_rep])

    # V07: Derived row without transform_id
    r_der = replace(_ok_record(evidence_class="Derived"), transform_id=None)
    assert "V07" in _rule_ids([r_der])

    # V08: Bounded open bin missing fx_high_open=True
    r_bnd = replace(
        _ok_record(
            evidence_class="Bounded",
            source_c=None,
            source_c_min=1000.0,
            source_c_max=None,
            temperature_basis="bin_bounds",
        ),
        fx_high_open=False,
    )
    assert "V08" in _rule_ids([r_bnd])

    # V09 & V10: Tampered fx and mismatched accessible_exergy_mwh
    r_tamp = replace(_ok_record(), fx=0.95)
    rules_tamp = _rule_ids([r_tamp])
    assert "V09" in rules_tamp and "V10" in rules_tamp

    # V11: Heat source_c < sink_c
    r_phys = replace(_ok_record(), source_c=10.0, sink_c=20.0)
    assert "V11" in _rule_ids([r_phys])


def test_v12_v13_second_law_and_heat_pump_exception():
    # V12 + V13: Boiler magically creating energy AND exergy fails both V12 and V13
    fin = _ok_record(
        record_id="BAD-1",
        chain_id="CHAIN-BAD",
        stage="final",
        stream_type="electricity",
        carrier="electricity",
        energy_value=1.0,
        energy_unit="MWh_e",
        source_value=1.0,
        source_c=None,
        sink_c=20.0,
        temperature_basis=None,
        device_type=None,
        exergy_method_id="electricity.work_equivalent.v1",
    )
    use_bad = _ok_record(
        record_id="BAD-2",
        chain_id="CHAIN-BAD",
        stage="useful",
        device_type="boiler",
        energy_value=10.0,
        energy_unit="MWh_th",
        source_value=10.0,
        source_c=80.0,
        sink_c=20.0,
    )
    rules = _rule_ids([fin, use_bad])
    assert "V12" in rules and "V13" in rules

    # Heat pump with COP 3.0 increases energy (1 -> 3 MWh) but reduces exergy (1 -> 0.51 MWh_ex): ZERO warnings!
    use_hp = _ok_record(
        record_id="HP-2",
        chain_id="CHAIN-HP",
        stage="useful",
        device_type="heat_pump",
        energy_value=3.0,
        energy_unit="MWh_th",
        source_value=3.0,
        source_c=80.0,
        sink_c=20.0,
    )
    fin_hp = replace(fin, record_id="HP-1", chain_id="CHAIN-HP")
    assert _rule_ids([fin_hp, use_hp]) == set()


def test_v14_v15_v16_v17_v18_gates():
    # V14: non-redistributable blocked in release mode and stripped by filter_public_release
    r_priv = _ok_record(
        record_id="IEA-1", redistributable="N", license="Proprietary-IEA"
    )
    assert "V14" in _rule_ids([r_priv], release_mode=True)
    assert filter_public_release([r_priv]) == []

    # V15: example row blocked in release mode
    r_ex = _ok_record(record_id="EXAMPLE-0001", data_quality_flag="example")
    assert "V15" in _rule_ids([r_ex], release_mode=True)
    assert filter_public_release([r_ex]) == []

    # V16: heat row missing temperature_basis warns
    r_tb = _ok_record(temperature_basis=None)
    assert "V16" in _rule_ids([r_tb])

    # V17: reversed period dates
    r_dt = _ok_record(period_start="2024-12-31", period_end="2024-01-01")
    assert "V17" in _rule_ids([r_dt])

    # V18: substitution primary row forced to carry fx is rejected
    r_sub = replace(
        _ok_record(
            stage="primary",
            stream_type="electricity",
            carrier="electricity",
            energy_unit="MWh_e",
            primary_equivalence_method="substitution",
            source_c=None,
            temperature_basis=None,
            exergy_method_id="not_computed.substitution.v1",
        ),
        fx=1.0,
        accessible_exergy_mwh=10.0,
    )
    assert "V18" in _rule_ids([r_sub])


def test_reference_physics_and_sources_validate_against_json_schema():
    refs = build_reference_physics_records()
    validated, report = validate_records(refs, release_mode=True, annotate=True)
    assert report.ok
    assert report.warned == 0
    assert report.passed == len(refs)

    rec_schema = load_record_schema()
    rec_validator = jsonschema.Draft202012Validator(rec_schema)
    for rec in validated:
        errs = list(rec_validator.iter_errors(rec.to_dict()))
        assert not errs, f"{rec.record_id} schema errors: {[e.message for e in errs]}"

    from importlib import resources

    src_schema = json.loads(
        resources.files("exergy_ledger")
        .joinpath("data/exergy_ledger_source_v0.2.schema.json")
        .read_text(encoding="utf-8")
    )
    src_validator = jsonschema.Draft202012Validator(src_schema)
    for src in load_sources():
        errs = list(src_validator.iter_errors(src))
        assert not errs, (
            f"{src['source_id']} schema errors: {[e.message for e in errs]}"
        )
