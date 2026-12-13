"""The oracle must agree with the package it is meant to check.

If these two implementations ever diverge, either the physics changed or one of
them is wrong. A benchmark whose answer key came from the code under test cannot
tell the difference, which is why this file exists.
"""

from __future__ import annotations

import pytest
from exergy_rl import oracle

from exergy_ledger import constants, quality

TEMPS = [30, 45, 60, 80, 95, 120, 180, 250, 400, 700, 1000, 1400]
SINKS = [0.0, 5.0, 15.0, 20.0, 25.0, 30.0]


@pytest.mark.parametrize("source_c", TEMPS)
@pytest.mark.parametrize("sink_c", SINKS)
def test_isothermal_matches_package(source_c: float, sink_c: float) -> None:
    assert oracle.fx_isothermal(source_c, sink_c) == pytest.approx(
        quality.carnot_exergy_factor_c(source_c, sink_c), abs=1e-12
    )


@pytest.mark.parametrize("source_c", TEMPS)
@pytest.mark.parametrize("sink_c", SINKS)
def test_petela_and_blackbody_match_package(source_c: float, sink_c: float) -> None:
    assert oracle.fx_petela(sink_c) == pytest.approx(
        quality.petela_solar_exergy_factor_c(sink_c), abs=1e-12
    )
    assert oracle.fx_blackbody(source_c, sink_c) == pytest.approx(
        quality.blackbody_radiation_exergy_factor_c(source_c, sink_c), abs=1e-12
    )


@pytest.mark.parametrize("source_c", TEMPS)
@pytest.mark.parametrize("sink_c", SINKS)
def test_sensible_matches_package(source_c: float, sink_c: float) -> None:
    for drop in (40.0, 15.0, 1.0):
        return_c = source_c - drop
        if not (sink_c <= return_c <= source_c):
            continue
        assert oracle.fx_sensible(source_c, return_c, sink_c) == pytest.approx(
            quality.sensible_logmean_exergy_factor_c(source_c, return_c, sink_c),
            abs=1e-12,
        )


@pytest.mark.parametrize("cold_c", [-40.0, -20.0, 0.0, 7.0, 12.0])
@pytest.mark.parametrize("ambient_c", [20.0, 25.0, 30.0, 35.0])
def test_cooling_matches_package(cold_c: float, ambient_c: float) -> None:
    assert oracle.fx_cooling(cold_c, ambient_c) == pytest.approx(
        quality.cooling_exergy_factor_c(cold_c, ambient_c), abs=1e-12
    )


@pytest.mark.parametrize("carrier", ["methane", "hydrogen", "coal", "diesel"])
def test_declared_fuel_factors_match_package(carrier: str) -> None:
    for basis in oracle.FUEL_EXERGY_FACTORS[carrier]:
        assert oracle.fx_fuel(carrier, basis) == quality.fuel_lookup_exergy_factor(
            carrier, basis
        )


@pytest.mark.parametrize("unit", ["kWh", "MWh_th", "GJ", "MMBtu", "toe", "ktoe"])
def test_declared_unit_factors_match_package(unit: str) -> None:
    assert oracle.to_mwh(7.0, unit) == pytest.approx(
        constants.to_mwh(7.0, unit), rel=1e-15
    )
    assert oracle.mwh_to(oracle.to_mwh(7.0, unit), unit) == pytest.approx(
        7.0, rel=1e-12
    )


def test_hand_derived_carnot_is_exact() -> None:
    """The 80 C case is arithmetic anyone can redo: 1 - 293.15/353.15."""
    assert oracle.fx_isothermal(80.0, 20.0) == pytest.approx(
        1.0 - 293.15 / 353.15, abs=1e-15
    )


def test_open_bin_asserts_only_a_lower_bound() -> None:
    bounds = oracle.bin_bounds(1000.0, None, 20.0)
    assert bounds["fx_high"] is None
    assert bounds["fx_high_open"] is True
    assert float(bounds["fx_low"]) == pytest.approx(0.769744, abs=1e-6)


def test_gauge_to_absolute_adds_one_atmosphere() -> None:
    assert oracle.gauge_to_abs_bar(10.0) == pytest.approx(11.01325, abs=1e-12)
    assert oracle.steam_saturation_c(oracle.gauge_to_abs_bar(10.0)) == pytest.approx(
        184.1, abs=0.2
    )


def test_oracle_rejects_impossible_states() -> None:
    with pytest.raises(ValueError):
        oracle.fx_isothermal(10.0, 20.0)
    with pytest.raises(ValueError):
        oracle.fx_cooling(30.0, 25.0)
    with pytest.raises(ValueError):
        oracle.fx_sensible(80.0, 90.0, 20.0)
    with pytest.raises(KeyError):
        oracle.fx_fuel("unobtainium", "HHV")
