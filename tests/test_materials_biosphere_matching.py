"""Materials, biosphere, exergy-matching views, and symbiosis matching fields."""

from __future__ import annotations

import math

import pytest

from exergy_ledger.biosphere_companion import (
    OPEN_LICENSES,
    SOLAR_PETELA_FX,
    default_biosphere_stocks,
    default_restoration_benchmarks,
    ideal_mixing_work_kj_per_mol,
    restoration_floors,
    separation_floor_mwh_per_unit,
)
from exergy_ledger.materials_companion import (
    STREAM_CLASSES,
    TARGET_APPLICATIONS,
    build_waste_feedstock_matches,
    default_material_streams,
    ideal_mixing_separation_mwh_per_t,
    mole_fraction,
    per_tonne_of_material,
)
from exergy_ledger.models import LedgerRecord

MATERIAL_CODES = ("Cu", "Li", "Co", "Ni", "NdPr_REE", "Al", "Ti", "Fe", "Si", "P")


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


def test_material_streams_cover_every_curated_material() -> None:
    streams = default_material_streams()
    assert {s.material_code for s in streams} == set(MATERIAL_CODES)
    assert {s.stream_class for s in streams} <= STREAM_CLASSES
    assert all(s.redistributable == "Y" for s in streams)
    assert all(s.license in OPEN_LICENSES for s in streams)
    assert all(s.data_quality_flag != "example" for s in streams)
    # No tonnage is curated, so nothing can be mistaken for a measured inventory.
    assert all(s.mass_kt_per_yr is None and s.year is None for s in streams)
    assert all(s.ambient_sink_c in (20.0, 25.0) for s in streams)


def test_ideal_mixing_work_is_exact_and_monotone() -> None:
    x = mole_fraction(0.5, 63.546, 95.0)
    target = 0.5 / 63.546
    gauge = 99.5 / 95.0
    assert x == pytest.approx(target / (target + gauge), rel=1e-15)

    def exact(grade: float) -> float:
        frac = mole_fraction(grade, 63.546, 95.0)
        mixture = frac * 63.546 + (1.0 - frac) * 95.0
        kj = (
            -0.00831446261815324
            * 293.15
            * (frac * math.log(frac) + (1.0 - frac) * math.log(1.0 - frac))
        )
        return kj * (1e6 / mixture) * 1e-3 / 3600.0

    for grade in (0.15, 0.5, 22.0, 95.0):
        assert ideal_mixing_separation_mwh_per_t(grade, 63.546, 95.0) == pytest.approx(
            exact(grade), rel=1e-12
        )
    # Per tonne of contained material, diluter streams need more reversible work.
    per_material = [
        ideal_mixing_separation_mwh_per_t(g, 63.546, 95.0) / (g / 100.0)
        for g in (0.15, 0.5, 22.0, 95.0)
    ]
    assert per_material == sorted(per_material, reverse=True)
    # Reduction Gibbs baselines stay per tonne of metal (never scaled by 1/grade).
    cu_ore = next(s for s in default_material_streams() if s.stream_id == "MAT-CU-ORE")
    assert cu_ore.min_reduction_mwh_ex_per_t == pytest.approx(2.0)
    assert cu_ore.theoretical_min_mwh_ex_per_t == pytest.approx(
        ideal_mixing_separation_mwh_per_t(0.5, 63.546, 95.0) / 0.005 + 2.0, rel=1e-12
    )
    assert per_tonne_of_material(cu_ore) == pytest.approx(
        cu_ore.theoretical_min_mwh_ex_per_t
    )


def test_invalid_material_inputs_are_rejected() -> None:
    for bad_grade in (0.0, 100.0, -1.0, float("nan")):
        with pytest.raises(ValueError):
            mole_fraction(bad_grade, 63.546, 95.0)
    with pytest.raises(ValueError):
        mole_fraction(0.5, 0.0, 95.0)
    with pytest.raises(ValueError):
        ideal_mixing_separation_mwh_per_t(0.5, 63.546, 95.0, sink_c=-300.0)


def test_waste_feedstock_matches_are_per_tonne_of_material() -> None:
    streams = default_material_streams()
    matches = build_waste_feedstock_matches(streams)
    index = {s.stream_id: s for s in streams}
    assert {m.target_application for m in matches} <= TARGET_APPLICATIONS
    assert all(m.redistributable == "Y" for m in matches)
    saved = [m.exergy_saved_mwh_ex_per_t for m in matches]
    assert saved == sorted(saved, reverse=True)
    # Every match compares a secondary stream to the same material's virgin baseline.
    for match in matches:
        waste = index[match.waste_stream_id]
        virgin = index[match.virgin_baseline_stream_id]
        assert waste.material_code == virgin.material_code
        assert waste.stream_class != "virgin_ore"
        expected = max(
            0.0, per_tonne_of_material(virgin) - per_tonne_of_material(waste)
        )
        assert match.exergy_saved_mwh_ex_per_t == pytest.approx(expected)
        assert match.entropy_avoided_mj_per_k_per_t == pytest.approx(
            expected * 3600.0 / 293.15
        )


def test_biosphere_stocks_and_restoration_floors() -> None:
    stocks = default_biosphere_stocks()
    assert len(stocks) >= 6
    assert all(s.redistributable == "Y" and s.license in OPEN_LICENSES for s in stocks)
    assert all(s.fidelity_tier in {"F0", "F1", "F2", "F3"} for s in stocks)
    assert SOLAR_PETELA_FX == pytest.approx(0.9324, abs=1e-4)
    first = stocks[0]
    assert first.captured_solar_exergy_mwh_per_km2_yr() == pytest.approx(
        first.incident_solar_mwh_per_km2_yr * SOLAR_PETELA_FX
    )
    assert not hasattr(first, "npp_invented")

    benches = default_restoration_benchmarks()
    assert len(benches) >= 6
    assert all(b.redistributable == "Y" and b.license in OPEN_LICENSES for b in benches)
    floors = restoration_floors()
    assert [f["headroom_mwh_ex_per_unit"] for f in floors] == sorted(
        (f["headroom_mwh_ex_per_unit"] for f in floors), reverse=True
    )
    for row in floors:
        assert (
            row["theoretical_min_mwh_ex_per_unit"] <= row["empirical_mwh_ex_per_unit"]
        )
        assert 0.0 <= row["second_law_efficiency"] <= 1.0


def test_restoration_floor_math_is_exact() -> None:
    r = 0.00831446261815324
    t0 = 293.15
    expected_kj = r * t0 * abs(math.log(420.0 / 1.0e6))
    assert ideal_mixing_work_kj_per_mol(420.0, 1.0e6, sink_c=20.0) == pytest.approx(
        expected_kj, rel=1e-12
    )
    assert ideal_mixing_work_kj_per_mol(500.0, 500.0, sink_c=20.0) == 0.0
    assert separation_floor_mwh_per_unit(420.0, 1.0e6, 0.0) == 0.0
    assert separation_floor_mwh_per_unit(420.0, 1.0e6, 22722.0) == pytest.approx(
        expected_kj * 22722.0 * 1e-3 / 3600.0, rel=1e-12
    )
    with pytest.raises(ValueError):
        ideal_mixing_work_kj_per_mol(0.0, 10.0, sink_c=20.0)
    with pytest.raises(ValueError):
        separation_floor_mwh_per_unit(420.0, 10.0, -1.0)
