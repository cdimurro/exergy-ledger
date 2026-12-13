"""Energy-unit conversion for the accounting contract.

Factors come from ``quantity_quality.units`` when the kernel is installed; the
stdlib fallback repeats the same definitions so a standalone install converts
identically. Volume and mass never become energy without a declared heat
content: a national average is not evidence for a site decision.
"""

from __future__ import annotations

from typing import Any

try:  # optional kernel dependency, exactly mirrored below
    from quantity_quality.units import MWH_PER_BTU_IT as _KERNEL_MWH_PER_BTU_IT
    from quantity_quality.units import MWH_PER_US_THERM as _KERNEL_MWH_PER_US_THERM
except ImportError:  # pragma: no cover - depends on the install
    _KERNEL_MWH_PER_BTU_IT = None
    _KERNEL_MWH_PER_US_THERM = None

JOULES_PER_MWH = 3.6e9
JOULES_PER_BTU_IT = 1055.05585262
MWH_PER_BTU_IT = (
    _KERNEL_MWH_PER_BTU_IT
    if _KERNEL_MWH_PER_BTU_IT is not None
    else JOULES_PER_BTU_IT / JOULES_PER_MWH
)
MWH_PER_US_THERM = (
    _KERNEL_MWH_PER_US_THERM
    if _KERNEL_MWH_PER_US_THERM is not None
    else 105_480_400.0 / JOULES_PER_MWH
)
MWH_PER_MMBTU_IT = 1_000_000.0 * MWH_PER_BTU_IT
MWH_PER_TONHOUR = 12_000.0 * MWH_PER_BTU_IT

_ENERGY_TO_MWH: dict[str, float] = {
    "wh": 1e-6,
    "kwh": 1e-3,
    "mwh": 1.0,
    "gwh": 1e3,
    "twh": 1e6,
    "j": 1.0 / JOULES_PER_MWH,
    "kj": 1.0 / 3.6e6,
    "mj": 1.0 / 3600.0,
    "gj": 1.0 / 3.6,
    "btu": MWH_PER_BTU_IT,
    "btu_it": MWH_PER_BTU_IT,
    "mmbtu": MWH_PER_MMBTU_IT,
    "mmbtu_it": MWH_PER_MMBTU_IT,
    "therm": MWH_PER_US_THERM,
    "us_therm": MWH_PER_US_THERM,
    "dekatherm": 10.0 * MWH_PER_US_THERM,
    "dth": 10.0 * MWH_PER_US_THERM,
    "tonhour": MWH_PER_TONHOUR,
    "tonh": MWH_PER_TONHOUR,
    "trh": MWH_PER_TONHOUR,
}

_ALIASES = {
    "therms": "therm",
    "mmbtus": "mmbtu",
    "btus": "btu",
    "kwhs": "kwh",
    "mwhs": "mwh",
    "gwhs": "gwh",
    "dths": "dth",
    "dekatherms": "dekatherm",
    "ton_hour": "tonhour",
    "ton_hours": "tonhour",
    "tonhours": "tonhour",
    "trhs": "trh",
    "joule": "j",
    "joules": "j",
    "kilojoules": "kj",
    "megajoules": "mj",
    "gigajoules": "gj",
    "kilowatthours": "kwh",
    "megawatthours": "mwh",
}

VOLUME_MASS_UNITS = frozenset(
    {
        "scf",
        "ccf",
        "mcf",
        "mmcf",
        "ft3",
        "cf",
        "m3",
        "cubicmeter",
        "cubicmetre",
        "gal",
        "gallon",
        "gallons",
        "l",
        "liter",
        "liters",
        "litre",
        "litres",
        "bbl",
        "barrel",
        "barrels",
        "lb",
        "lbs",
        "pound",
        "pounds",
        "kg",
        "tonne",
        "tonnes",
        "ton",
        "tons",
        "shortton",
    }
)

_VOLUME_ALIASES = {
    "ft^3": "ft3",
    "cubic_meter": "m3",
    "cubic_metre": "m3",
    "cubicfeet": "ft3",
    "cubicfoot": "ft3",
    "barrels": "barrels",
    "gals": "gal",
    "kg": "kg",
}


def canonical_unit(unit: str) -> str:
    """Fold a written unit onto its table key, dropping a carrier suffix."""

    key = str(unit or "").strip().lower().replace(" ", "_").replace("-", "_")
    key = _ALIASES.get(key, _VOLUME_ALIASES.get(key, key))
    if key in _ENERGY_TO_MWH or key in VOLUME_MASS_UNITS:
        return key
    if key.endswith("s") and key[:-1] in _ENERGY_TO_MWH:
        return key[:-1]
    base = key.partition("_")[0]
    return base if base else key


def is_volume_or_mass_unit(unit: str) -> bool:
    return canonical_unit(unit) in VOLUME_MASS_UNITS


def _missing(reason: str, field: str) -> dict[str, Any]:
    return {
        "ok": False,
        "status": "missing_evidence",
        "reason": reason,
        "missing_field": field,
    }


def _basis_label(basis: str | None) -> str | None:
    text = str(basis or "").strip().upper()
    return text or None


def _basis_scale(basis: str | None, hhv_to_lhv_ratio: float) -> float:
    # HHV/LHV ratio > 1: the same fuel measured on LHV carries less energy.
    return 1.0 / float(hhv_to_lhv_ratio) if _basis_label(basis) == "LHV" else 1.0


def convert_energy_unit(
    value: float,
    unit: str,
    *,
    heat_content_mmbtu_per_unit: float | None = None,
    hhv_to_lhv_ratio: float | None = None,
    price_basis: str | None = None,
    target_basis: str | None = None,
) -> dict[str, Any]:
    """Convert ``value`` of ``unit`` to MWh, withholding rather than guessing.

    ``heat_content_mmbtu_per_unit`` is MMBtu per one ``unit`` of volume or mass,
    on ``price_basis``. ``hhv_to_lhv_ratio`` is HHV/LHV (> 1).
    """

    key = canonical_unit(unit)
    evidence = "standard_unit_definition"
    if key in VOLUME_MASS_UNITS:
        if heat_content_mmbtu_per_unit is None:
            return _missing("Need heat content", "heat_content")
        mwh_per_unit = float(heat_content_mmbtu_per_unit) * MWH_PER_MMBTU_IT
        evidence = "declared_heat_content"
    elif key in _ENERGY_TO_MWH:
        mwh_per_unit = _ENERGY_TO_MWH[key]
    else:
        return {
            "ok": False,
            "status": "unsupported_unit",
            "reason": f"Unsupported energy unit: {unit}",
            "missing_field": None,
        }
    energy = float(value) * mwh_per_unit
    scale = 1.0
    source_basis, goal_basis = _basis_label(price_basis), _basis_label(target_basis)
    if source_basis and goal_basis and source_basis != goal_basis:
        if hhv_to_lhv_ratio is None:
            return _missing(
                "Conversion evidence required between HHV and LHV", "hhv_to_lhv_ratio"
            )
        scale = _basis_scale(target_basis, hhv_to_lhv_ratio) / _basis_scale(
            price_basis, hhv_to_lhv_ratio
        )
        energy *= scale
    return {
        "ok": True,
        "status": "converted",
        "value": energy,
        "unit": "MWh",
        "input_value": float(value),
        "input_unit": unit,
        "canonical_unit": key,
        "mwh_per_unit": mwh_per_unit,
        "energy_basis": goal_basis or source_basis,
        "basis_scale": scale,
        "heat_content_mmbtu_per_unit": heat_content_mmbtu_per_unit,
        "evidence": evidence,
    }
