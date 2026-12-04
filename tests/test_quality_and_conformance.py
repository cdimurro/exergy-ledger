"""Conforming quality math, notation verification, and T0 recomputation tests."""

from __future__ import annotations

import math

import pytest

from exergy_ledger import (
    CANONICAL_T0_C,
    LedgerRecord,
    carnot_exergy_factor_c,
    compute_quality,
    cooling_exergy_factor_c,
    fuel_lookup_exergy_factor,
    petela_solar_exergy_factor_c,
    recompute_record_t0,
    recompute_records_t0,
    sensible_logmean_exergy_factor_c,
    verify_ledger_notation,
)
from exergy_ledger.ingesters import build_reference_physics_records


def test_exact_conformance_with_quantity_and_quality_kernel():
    """Verify exact numerical match against installed quantity-and-quality 0.13.3."""
    qq = pytest.importorskip("quantity_quality")

    # Isothermal Carnot at 80 C and 184.13 C vs T0 = 20 C
    assert math.isclose(
        carnot_exergy_factor_c(80.0, 20.0),
        qq.thermal_exergy_factor_c(80.0, 20.0),
        rel_tol=1e-12,
    )
    assert math.isclose(
        carnot_exergy_factor_c(184.1303, 20.0),
        qq.thermal_exergy_factor_c(184.1303, 20.0),
        rel_tol=1e-12,
    )

    # Sensible log-mean heat 80 -> 60 C vs T0 = 20 C
    assert math.isclose(
        sensible_logmean_exergy_factor_c(80.0, 60.0, 20.0),
        qq.sensible_heat_exergy_factor_c(80.0, 60.0, 20.0),
        rel_tol=1e-12,
    )

    # Cooling below ambient: 7 C chilled water vs 30 C ambient
    assert math.isclose(
        cooling_exergy_factor_c(7.0, 30.0),
        qq.cooling_exergy_factor_c(7.0, 30.0),
        rel_tol=1e-12,
    )

    # Petela solar radiation at T0 = 20 C
    assert math.isclose(
        petela_solar_exergy_factor_c(20.0),
        qq.petela_exergy_factor(20.0 + 273.15),
        rel_tol=1e-12,
    )

    # Chemical exergy fuel presets match quantity-and-quality FUEL_FACTORS 1:1
    for carrier_name, basis_map in qq.FUEL_FACTORS.items():
        for basis_name, expected_fx in basis_map.items():
            assert math.isclose(
                fuel_lookup_exergy_factor(carrier_name, basis_name),
                expected_fx,
                rel_tol=1e-12,
            )

    # Cross-check generated point notation directly inside quantity_quality.verify_notation
    ref_by_id = {r.record_id: r for r in build_reference_physics_records()}
    for rid in ("REF-0002", "REF-0005", "REF-0010", "REF-0014"):
        res = qq.verify_notation(ref_by_id[rid].notation)
        assert res.verifiable and res.agrees, (
            f"qq.verify_notation rejected {rid}: {ref_by_id[rid].notation} ({res})"
        )


def test_open_ended_gt1000c_and_closed_bounded_bins():
    rec_closed = compute_quality(
        LedgerRecord(
            record_id="T-CLOSED",
            chain_id="C-CLOSED",
            stage="useful",
            geo_code="DEU",
            sector_code="17",
            end_use="process_heat",
            period_start="2021-01-01",
            period_end="2021-12-31",
            stream_type="heat",
            carrier="heat_unspecified",
            energy_value=1000.0,
            energy_unit="MWh_th",
            source_c_min=100.0,
            source_c_max=400.0,
            sink_c=CANONICAL_T0_C,
            temperature_basis="bin_bounds",
            exergy_method_id="thermal.carnot.constant_temperature.v1",
            fidelity_tier="F1",
            evidence_class="Bounded",
            source_id="SRC-IHEU",
            source_record_ref="test:1",
            license="CC-BY-4.0",
            redistributable="Y",
            retrieved_date="2026-01-01",
        )
    )
    assert rec_closed.fx is None
    assert rec_closed.fx_high_open is False
    assert math.isclose(rec_closed.fx_low or 0.0, 1.0 - 293.15 / 373.15, rel_tol=1e-9)
    assert math.isclose(rec_closed.fx_high or 0.0, 1.0 - 293.15 / 673.15, rel_tol=1e-9)
    assert (
        rec_closed.notation == "1000 MWh_th, fx = 0.21-0.56 [Th = 100-400 C, T0 = 20 C]"
    )
    ok, _ = verify_ledger_notation(rec_closed.notation)
    assert ok

    rec_open = compute_quality(
        LedgerRecord(
            record_id="T-OPEN",
            chain_id="C-OPEN",
            stage="useful",
            geo_code="DEU",
            sector_code="2410",
            end_use="process_heat",
            period_start="2021-01-01",
            period_end="2021-12-31",
            stream_type="heat",
            carrier="heat_unspecified",
            energy_value=500.0,
            energy_unit="MWh_th",
            source_c_min=1000.0,
            source_c_max=None,
            sink_c=CANONICAL_T0_C,
            temperature_basis="bin_bounds",
            exergy_method_id="thermal.carnot.constant_temperature.v1",
            fidelity_tier="F1",
            evidence_class="Bounded",
            source_id="SRC-IHEU",
            source_record_ref="test:2",
            license="CC-BY-4.0",
            redistributable="Y",
            retrieved_date="2026-01-01",
        )
    )
    assert rec_open.fx is None
    assert rec_open.fx_high is None
    assert rec_open.fx_high_open is True
    assert rec_open.accessible_exergy_mwh_high is None
    assert rec_open.notation == "500 MWh_th, fx >= 0.77 [Th > 1000 C, T0 = 20 C]"
    ok_open, _ = verify_ledger_notation(rec_open.notation)
    assert ok_open


def test_verify_ledger_notation_detects_tampering():
    ok, _ = verify_ledger_notation(
        "3 MWh_th, fx = 0.145 [Ts = 80 C, Tr = 60 C, T0 = 20 C]"
    )
    assert ok
    ok_bad, _ = verify_ledger_notation(
        "3 MWh_th, fx = 0.500 [Ts = 80 C, Tr = 60 C, T0 = 20 C]"
    )
    assert not ok_bad
    ok_cool, _ = verify_ledger_notation(
        "4.5 MWh_cooling, fx = 0.082 [Tcold = 7 C, T0 = 30 C]"
    )
    assert ok_cool
    ok_solar, _ = verify_ledger_notation("1 MWh_solar, fx = 0.932 [T0 = 20 C]")
    assert ok_solar


def test_recompute_t0_uniform_and_per_geography():
    refs = build_reference_physics_records()
    recomp_25 = recompute_records_t0(refs, sink_c=25.0)
    by_id_20 = {r.record_id: r for r in refs}
    by_id_25 = {r.record_id: r for r in recomp_25}

    # 80 C isothermal heat drops from 0.1699 -> 0.1557 when T0 rises 20 -> 25 C
    assert by_id_25["REF-0002"].sink_c == 25.0
    assert (by_id_25["REF-0002"].fx or 0) < (by_id_20["REF-0002"].fx or 0)
    assert math.isclose(
        by_id_25["REF-0002"].fx or 0.0, 1.0 - 298.15 / 353.15, rel_tol=1e-9
    )

    # Electricity remains 1.0 and fuel chemical exergy keeps its 25 C lookup
    assert by_id_25["REF-0001"].fx == 1.0
    assert by_id_25["REF-0006"].fx == 0.93

    # Open >1000 C bin updates fx_low and stays open
    assert by_id_25["REF-0018"].fx_high_open is True
    assert by_id_25["REF-0018"].fx_high is None
    assert math.isclose(
        by_id_25["REF-0018"].fx_low or 0.0, 1.0 - 298.15 / 1273.15, rel_tol=1e-9
    )

    # Ambient-anchored <100 C bin tracks T0 cleanly
    lt100 = compute_quality(
        LedgerRecord(
            record_id="LT100",
            chain_id="C-LT100",
            stage="useful",
            geo_code="SWE",
            sector_code="17",
            end_use="process_heat",
            period_start="2021-01-01",
            period_end="2021-12-31",
            stream_type="heat",
            carrier="heat_unspecified",
            energy_value=10.0,
            energy_unit="TWh_th",
            source_c_min=20.0,
            source_c_max=100.0,
            sink_c=20.0,
            temperature_basis="bin_bounds",
            exergy_method_id="thermal.carnot.constant_temperature.v1",
            fidelity_tier="F1",
            evidence_class="Bounded",
            source_id="SRC-IHEU",
            source_record_ref="test:lt100",
            transform_params='{"lower_bound_is_ambient": true}',
            license="CC-BY-4.0",
            redistributable="Y",
            retrieved_date="2026-01-01",
        )
    )
    cold_swe = recompute_records_t0([lt100], geo_sink_map={"SWE": 5.0})[0]
    assert cold_swe.sink_c == 5.0
    assert cold_swe.source_c_min == 5.0
    assert cold_swe.fx_low == 0.0
    assert math.isclose(cold_swe.fx_high or 0.0, 1.0 - 278.15 / 373.15, rel_tol=1e-9)

    # Cooling ambient update opt-in
    chiller_updated = recompute_record_t0(
        by_id_20["REF-0014"], sink_c=35.0, update_cooling_ambient=True
    )
    assert chiller_updated.ambient_sink_c == 35.0
    assert math.isclose(chiller_updated.fx or 0.0, 308.15 / 280.15 - 1.0, rel_tol=1e-9)
