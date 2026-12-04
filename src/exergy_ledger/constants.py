"""Physical constants, unit conversion factors, and method-ID alignment."""

from __future__ import annotations

import math

SPEC_VERSION = "0.2"
KELVIN_OFFSET = 273.15
T_SUN_K = 5778.0
CANONICAL_T0_C = 20.0
CHEMICAL_REF_C = 25.0
ATM_BAR = 1.01325
SECOND_LAW_TOLERANCE = 0.005

STAGE_ORDER: dict[str, int] = {
    "primary": 1,
    "secondary": 2,
    "final": 3,
    "useful": 4,
    "applied": 5,
}

# Exact chemical-exergy ratios from quantity-and-quality 0.13.3 (at T_chem = 25 C / 298.15 K).
FUEL_EXERGY_FACTORS: dict[str, dict[str, float]] = {
    "methane": {"HHV": 0.93, "LHV": 1.04},
    "natural_gas": {"HHV": 0.93, "LHV": 1.04},
    "hydrogen": {"HHV": 0.83, "LHV": 0.98},
    "diesel": {"LHV": 1.06},
    "gasoline": {"LHV": 1.07},
    "crude_oil": {"LHV": 1.06},
    "coal": {"LHV": 1.05},
}

UNIT_TO_MWH: dict[str, float] = {
    "Wh": 1e-6,
    "kWh": 1e-3,
    "MWh": 1.0,
    "GWh": 1e3,
    "TWh": 1e6,
    "MJ": 1.0 / 3600.0,
    "GJ": 1.0 / 3.6,
    "TJ": 1000.0 / 3.6,
    "PJ": 1e6 / 3.6,
    "EJ": 1e9 / 3.6,
    "MMBtu": 1.05505585262 / 3.6,
    "TBtu": 1_055_055.85262 / 3.6,
    "toe": 11.63,
    "ktoe": 11_630.0,
    "Mtoe": 11_630_000.0,
}

METHOD_V01_ALIASES: dict[str, str] = {
    "electricity_unity": "electricity.work_equivalent.v1",
    "mechanical_unity": "mechanical.work_equivalent.v1",
    "carnot_isothermal": "thermal.carnot.constant_temperature.v1",
    "sensible_logmean": "thermal.sensible.integrated.v1",
    "cold_carnot": "cooling.minimum_work.constant_temperature.v1",
    "fuel_chemical_lookup": "fuel.reference_factor.v1",
    "radiation_lookup": "solar.petela.v1",
    "other_documented": "other.documented.v1",
}

CANONICAL_METHODS: frozenset[str] = frozenset(
    {
        "electricity.work_equivalent.v1",
        "mechanical.work_equivalent.v1",
        "thermal.carnot.constant_temperature.v1",
        "thermal.phase_change.constant_temperature.v1",
        "thermal.sensible.integrated.v1",
        "cooling.minimum_work.constant_temperature.v1",
        "fuel.reference_factor.v1",
        "chemical.ratio.declared_basis.v1",
        "solar.petela.v1",
        "radiation.petela.blackbody.v1",
        "applied.exergy_only.v1",
        "not_computed.f0.v1",
        "not_computed.substitution.v1",
        "other.documented.v1",
    }
)


def extract_unit_prefix(unit: str) -> str:
    """Return the base energy unit prefix before any carrier suffix."""
    if not unit:
        raise ValueError("unit must be non-empty")
    return unit.split("_", 1)[0]


def to_mwh(value: float, unit: str) -> float:
    """Convert an energy value in any supported (possibly carrier-suffixed) unit to MWh."""
    if not math.isfinite(value):
        raise ValueError(f"energy value must be finite, got {value!r}")
    prefix = extract_unit_prefix(unit)
    factor = UNIT_TO_MWH.get(prefix)
    if factor is None:
        raise ValueError(
            f"unsupported energy unit prefix {prefix!r} from unit {unit!r}"
        )
    return value * factor


def normalize_method_id(method_id: str) -> str:
    """Normalize v0.1 short aliases to canonical quantity-and-quality method IDs."""
    return METHOD_V01_ALIASES.get(method_id, method_id)
