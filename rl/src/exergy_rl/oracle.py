"""Independent thermodynamic oracle for the Exergy Ledger RL program.

This module deliberately does **not** import :mod:`exergy_ledger`. Every derived
quantity is recomputed from first principles with 50-digit ``Decimal``
arithmetic, so a benchmark expected value and the package under test are two
independent implementations of the same physics. Agreement between them is then
evidence about the physics rather than evidence that the code agrees with
itself, which is the circularity defect described in
``benchmarks/REVIEW_PROTOCOL.md``.

Quantities that are *declared* rather than derived are marked in the callers:
fuel exergy-to-energy ratios and unit-conversion factors come from
``quantity-and-quality`` presets and SI definitions, so they can be cited but
not independently derived. ``oracle_type`` in the benchmark records which kind
of provenance each expected value carries.

Decimal note: converting through ``str`` avoids inheriting binary float error
from a caller that passes ``20.1``; the oracle is only as good as its inputs.
"""

from __future__ import annotations

from decimal import Decimal, localcontext

KELVIN_OFFSET = Decimal("273.15")
T_SUN_K = Decimal("5778.0")
CANONICAL_T0_C = Decimal("20.0")
PRECISION = 50

# Declared conversion factors (SI / quantity-and-quality presets), MWh per unit.
UNIT_TO_MWH: dict[str, Decimal] = {
    "Wh": Decimal("1e-6"),
    "kWh": Decimal("1e-3"),
    "MWh": Decimal("1"),
    "GWh": Decimal("1e3"),
    "TWh": Decimal("1e6"),
    "MJ": Decimal(1) / Decimal(3600),
    "GJ": Decimal(1) / Decimal("3.6"),
    "TJ": Decimal(1000) / Decimal("3.6"),
    "PJ": Decimal("1e6") / Decimal("3.6"),
    "EJ": Decimal("1e9") / Decimal("3.6"),
    "MMBtu": Decimal("1.05505585262") / Decimal("3.6"),
    "TBtu": Decimal("1055055.85262") / Decimal("3.6"),
    "toe": Decimal("11.63"),
    "ktoe": Decimal("11630"),
    "Mtoe": Decimal("11630000"),
}

# Declared chemical exergy / energy ratios at T_chem = 25 C (quantity-and-quality).
FUEL_EXERGY_FACTORS: dict[str, dict[str, Decimal]] = {
    "methane": {"HHV": Decimal("0.93"), "LHV": Decimal("1.04")},
    "natural_gas": {"HHV": Decimal("0.93"), "LHV": Decimal("1.04")},
    "hydrogen": {"HHV": Decimal("0.83"), "LHV": Decimal("0.98")},
    "diesel": {"LHV": Decimal("1.06")},
    "gasoline": {"LHV": Decimal("1.07")},
    "crude_oil": {"LHV": Decimal("1.06")},
    "coal": {"LHV": Decimal("1.05")},
}


def dec(value: float | int | str) -> Decimal:
    """Convert to Decimal through ``str`` so float error is not inherited."""
    return value if isinstance(value, Decimal) else Decimal(str(value))


def kelvin(celsius: float | Decimal) -> Decimal:
    """Absolute temperature in K from a Celsius input."""
    return dec(celsius) + KELVIN_OFFSET


def fx_isothermal(source_c: float, sink_c: float = 20.0) -> float:
    """Isothermal heat at ``source_c`` against ``sink_c``: 1 - T0 / Th."""
    th, t0 = kelvin(source_c), kelvin(sink_c)
    if th <= 0 or t0 <= 0:
        raise ValueError("temperatures must be above absolute zero")
    if th < t0:
        raise ValueError("source must be at or above the sink")
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return float(Decimal(1) - t0 / th)


def fx_sensible(source_c: float, return_c: float, sink_c: float = 20.0) -> float:
    """Integrated sensible heat between supply and return: 1 - T0 ln(Ts/Tr)/(Ts-Tr)."""
    ts, tr, t0 = kelvin(source_c), kelvin(return_c), kelvin(sink_c)
    if ts <= 0 or tr <= 0 or t0 <= 0:
        raise ValueError("temperatures must be above absolute zero")
    if not (t0 <= tr <= ts):
        raise ValueError("require sink <= return <= source")
    with localcontext() as ctx:
        ctx.prec = PRECISION
        if ts == tr:
            return float(Decimal(1) - t0 / ts)
        return float(Decimal(1) - t0 * (ts / tr).ln() / (ts - tr))


def fx_cooling(cold_service_c: float, ambient_sink_c: float) -> float:
    """Below-ambient cooling exergy factor: Ta / Tc - 1."""
    tc, ta = kelvin(cold_service_c), kelvin(ambient_sink_c)
    if tc <= 0 or ta <= 0:
        raise ValueError("temperatures must be above absolute zero")
    if tc > ta:
        raise ValueError("cold service must be at or below ambient sink")
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return float(ta / tc - Decimal(1))


def _petela(ratio: Decimal) -> float:
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return float(
            Decimal(1) - Decimal(4) / Decimal(3) * ratio + (ratio**4) / Decimal(3)
        )


def fx_petela(sink_c: float = 20.0) -> float:
    """Petela (2003) undiluted solar radiation exergy factor at ``sink_c``."""
    return _petela(kelvin(sink_c) / T_SUN_K)


def fx_blackbody(source_c: float, sink_c: float = 20.0) -> float:
    """Petela blackbody factor for a declared emitter temperature."""
    te, t0 = kelvin(source_c), kelvin(sink_c)
    if te <= 0 or t0 <= 0 or te < t0:
        raise ValueError("emitter must be at or above the sink and above 0 K")
    return _petela(t0 / te)


def to_mwh(value: float, unit: str) -> float:
    """Convert an energy quantity (carrier suffix allowed) to MWh."""
    factor = UNIT_TO_MWH.get(unit.split("_", 1)[0])
    if factor is None:
        raise ValueError(f"unsupported energy unit {unit!r}")
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return float(dec(value) * factor)


def mwh_to(value_mwh: float, unit: str) -> float:
    """Convert MWh into ``unit`` (inverse of :func:`to_mwh`)."""
    factor = UNIT_TO_MWH.get(unit.split("_", 1)[0])
    if factor is None:
        raise ValueError(f"unsupported energy unit {unit!r}")
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return float(dec(value_mwh) / factor)


def fx_fuel(carrier: str, energy_basis: str) -> float:
    """Declared chemical exergy ratio for ``carrier`` on ``energy_basis``."""
    presets = FUEL_EXERGY_FACTORS.get(carrier)
    if not presets or energy_basis not in presets:
        raise KeyError(f"no declared preset for {carrier!r} on {energy_basis!r}")
    return float(presets[energy_basis])


def bin_bounds(
    source_c_min: float,
    source_c_max: float | None,
    sink_c: float = 20.0,
) -> dict[str, object]:
    """Exergy-factor interval for a closed or open-ended temperature bin."""
    low = fx_isothermal(source_c_min, sink_c)
    if source_c_max is None:
        return {"fx_low": low, "fx_high": None, "fx_high_open": True}
    return {
        "fx_low": low,
        "fx_high": fx_isothermal(source_c_max, sink_c),
        "fx_high_open": False,
    }


def accessible_exergy_mwh(energy_mwh: float, fx: float) -> float:
    """Accessible exergy from energy and a point exergy factor."""
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return float(dec(energy_mwh) * dec(fx))


def steam_saturation_c(pressure_bar_abs: float) -> float:
    """Saturation temperature (C) at ``pressure_bar_abs`` via CoolProp IAPWS-IF97.

    Kept here so temperature-from-pressure tasks can be graded without trusting
    the package's resolver; CoolProp is the shared physical reference.
    """
    from CoolProp.CoolProp import PropsSI

    return float(PropsSI("T", "P", pressure_bar_abs * 1e5, "Q", 0, "Water") - 273.15)


def gauge_to_abs_bar(pressure_bar_g: float) -> float:
    """Convert bar-gauge to bar-absolute using 1 atm = 1.01325 bar."""
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return float(dec(pressure_bar_g) + Decimal("1.01325"))
