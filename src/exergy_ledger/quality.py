"""Layer-3 deterministic exergy quality engine aligned with quantity-and-quality."""

from __future__ import annotations

import math
from dataclasses import replace

from .constants import (
    CANONICAL_T0_C,
    FUEL_EXERGY_FACTORS,
    KELVIN_OFFSET,
    STAGE_ORDER,
    T_SUN_K,
    normalize_method_id,
    to_mwh,
)
from .models import LedgerRecord
from .notation import format_notation, format_plain_gloss


def _require_finite(value: float, name: str) -> float:
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return float(value)


def carnot_exergy_factor_c(source_c: float, sink_c: float = CANONICAL_T0_C) -> float:
    """Isothermal thermal exergy factor: 1 - T0 / Th (K)."""
    th = _require_finite(source_c, "source_c") + KELVIN_OFFSET
    t0 = _require_finite(sink_c, "sink_c") + KELVIN_OFFSET
    if th <= 0.0 or t0 <= 0.0:
        raise ValueError("temperatures must be above absolute zero")
    if th < t0:
        raise ValueError(f"source_c ({source_c}) must be >= sink_c ({sink_c})")
    return 1.0 - (t0 / th)


def sensible_logmean_exergy_factor_c(
    source_c: float,
    return_c: float,
    sink_c: float = CANONICAL_T0_C,
) -> float:
    """Integrated sensible-heat exergy factor: 1 - T0 * ln(Ts/Tr) / (Ts - Tr)."""
    ts = _require_finite(source_c, "source_c") + KELVIN_OFFSET
    tr = _require_finite(return_c, "return_c") + KELVIN_OFFSET
    t0 = _require_finite(sink_c, "sink_c") + KELVIN_OFFSET
    if ts <= 0.0 or tr <= 0.0 or t0 <= 0.0:
        raise ValueError("temperatures must be above absolute zero")
    if not (t0 <= tr <= ts):
        raise ValueError(
            f"sensible temperatures must satisfy sink_c ({sink_c}) <= return_c ({return_c}) <= source_c ({source_c})"
        )
    if abs(ts - tr) < 1e-9:
        return 1.0 - (t0 / ts)
    return 1.0 - (t0 * math.log(ts / tr)) / (ts - tr)


def cooling_exergy_factor_c(cold_service_c: float, ambient_sink_c: float) -> float:
    """Cooling-service exergy factor below ambient: Tamb / Tc - 1."""
    tc = _require_finite(cold_service_c, "cold_service_c") + KELVIN_OFFSET
    ta = _require_finite(ambient_sink_c, "ambient_sink_c") + KELVIN_OFFSET
    if tc <= 0.0 or ta <= 0.0:
        raise ValueError("temperatures must be above absolute zero")
    if tc > ta:
        raise ValueError(
            f"cold_service_c ({cold_service_c}) must be <= ambient_sink_c ({ambient_sink_c})"
        )
    return (ta / tc) - 1.0


def petela_solar_exergy_factor_c(sink_c: float = CANONICAL_T0_C) -> float:
    """Petela (2003) undiluted blackbody solar radiation exergy factor."""
    t0 = _require_finite(sink_c, "sink_c") + KELVIN_OFFSET
    if t0 <= 0.0 or t0 >= T_SUN_K:
        raise ValueError("sink_c must be between absolute zero and solar temperature")
    ratio = t0 / T_SUN_K
    return 1.0 - (4.0 / 3.0) * ratio + (1.0 / 3.0) * (ratio**4)


def blackbody_radiation_exergy_factor_c(
    source_c: float,
    sink_c: float = CANONICAL_T0_C,
) -> float:
    """Petela blackbody radiation factor for a declared emitter temperature."""
    th = _require_finite(source_c, "source_c") + KELVIN_OFFSET
    t0 = _require_finite(sink_c, "sink_c") + KELVIN_OFFSET
    if th <= 0.0 or t0 <= 0.0 or th < t0:
        raise ValueError("emitter temperature must be >= sink temperature and > 0 K")
    ratio = t0 / th
    return 1.0 - (4.0 / 3.0) * ratio + (1.0 / 3.0) * (ratio**4)


def fuel_lookup_exergy_factor(carrier: str, energy_basis: str) -> float:
    """Return canonical chemical exergy ratio from quantity-and-quality presets."""
    fuel_map = FUEL_EXERGY_FACTORS.get(carrier)
    if not fuel_map or energy_basis not in fuel_map:
        raise KeyError(
            f"no chemical exergy preset for carrier={carrier!r}, energy_basis={energy_basis!r}"
        )
    return fuel_map[energy_basis]


def compute_quality(record: LedgerRecord) -> LedgerRecord:
    """Deterministically compute Layer-3 quality and Layer-4 presentation from Layer 2."""
    rec = replace(record)
    rec.exergy_method_id = normalize_method_id(rec.exergy_method_id)
    if rec.stage in STAGE_ORDER:
        rec.stage_order = STAGE_ORDER[rec.stage]

    # Normalize energy_mwh from energy_value and energy_unit when energy is present.
    if rec.energy_value is not None and rec.energy_unit:
        rec.energy_mwh = to_mwh(rec.energy_value, rec.energy_unit)
    elif rec.energy_value is None:
        rec.energy_mwh = None

    # Strict physics: counterfactual substitution primary energy MUST NOT carry fx.
    if rec.primary_equivalence_method == "substitution":
        rec.exergy_method_id = "not_computed.substitution.v1"
        rec.fx = None
        rec.fx_low = None
        rec.fx_high = None
        rec.fx_high_open = False
        rec.accessible_exergy_mwh = None
        rec.accessible_exergy_mwh_low = None
        rec.accessible_exergy_mwh_high = None
        rec.fidelity_tier = "F0"
        rec.notation = format_notation(rec)
        rec.plain_gloss = format_plain_gloss(rec)
        return rec

    method = rec.exergy_method_id
    if method == "applied.exergy_only.v1":
        rec.fx = None
        rec.fx_low = None
        rec.fx_high = None
        rec.fx_high_open = False
        rec.accessible_exergy_mwh_low = None
        rec.accessible_exergy_mwh_high = None
        rec.notation = format_notation(rec)
        rec.plain_gloss = format_plain_gloss(rec)
        return rec

    if method == "not_computed.f0.v1":
        rec.fx = None
        rec.fx_low = None
        rec.fx_high = None
        rec.fx_high_open = False
        rec.accessible_exergy_mwh = None
        rec.accessible_exergy_mwh_low = None
        rec.accessible_exergy_mwh_high = None
        rec.fidelity_tier = "F0"
        rec.notation = format_notation(rec)
        rec.plain_gloss = format_plain_gloss(rec)
        return rec

    # Bounded thermal bins (closed or open-ended upper bound).
    if rec.evidence_class == "Bounded" and method in {
        "thermal.carnot.constant_temperature.v1",
        "thermal.phase_change.constant_temperature.v1",
    }:
        t0 = CANONICAL_T0_C if rec.sink_c is None else rec.sink_c
        rec.sink_c = t0
        if rec.source_c_min is None:
            raise ValueError(
                f"{rec.record_id}: Bounded thermal row requires source_c_min"
            )
        rec.fx = None
        rec.accessible_exergy_mwh = None
        rec.fx_low = carnot_exergy_factor_c(rec.source_c_min, t0)
        if rec.source_c_max is not None:
            rec.fx_high = carnot_exergy_factor_c(rec.source_c_max, t0)
            rec.fx_high_open = False
        else:
            rec.fx_high = None
            rec.fx_high_open = True
        if rec.energy_mwh is not None:
            rec.accessible_exergy_mwh_low = rec.energy_mwh * rec.fx_low
            rec.accessible_exergy_mwh_high = (
                rec.energy_mwh * rec.fx_high if rec.fx_high is not None else None
            )
        rec.notation = format_notation(rec)
        rec.plain_gloss = format_plain_gloss(rec)
        return rec

    # Point methods
    rec.fx_low = None
    rec.fx_high = None
    rec.fx_high_open = False
    rec.accessible_exergy_mwh_low = None
    rec.accessible_exergy_mwh_high = None

    if method in {"electricity.work_equivalent.v1", "mechanical.work_equivalent.v1"}:
        rec.fx = 1.0
    elif method in {
        "thermal.carnot.constant_temperature.v1",
        "thermal.phase_change.constant_temperature.v1",
    }:
        if rec.source_c is None or rec.sink_c is None:
            raise ValueError(f"{rec.record_id}: {method} requires source_c and sink_c")
        rec.fx = carnot_exergy_factor_c(rec.source_c, rec.sink_c)
    elif method == "thermal.sensible.integrated.v1":
        if rec.source_c is None or rec.return_c is None or rec.sink_c is None:
            raise ValueError(
                f"{rec.record_id}: thermal.sensible.integrated.v1 requires source_c, return_c, sink_c"
            )
        rec.fx = sensible_logmean_exergy_factor_c(
            rec.source_c, rec.return_c, rec.sink_c
        )
    elif method == "cooling.minimum_work.constant_temperature.v1":
        if rec.cold_service_c is None or rec.ambient_sink_c is None:
            raise ValueError(
                f"{rec.record_id}: cooling method requires cold_service_c and ambient_sink_c"
            )
        rec.fx = cooling_exergy_factor_c(rec.cold_service_c, rec.ambient_sink_c)
    elif method == "solar.petela.v1":
        t0 = CANONICAL_T0_C if rec.sink_c is None else rec.sink_c
        rec.sink_c = t0
        rec.fx = petela_solar_exergy_factor_c(t0)
    elif method == "radiation.petela.blackbody.v1":
        if rec.source_c is None or rec.sink_c is None:
            raise ValueError(
                f"{rec.record_id}: radiation.petela.blackbody.v1 requires source_c and sink_c"
            )
        rec.fx = blackbody_radiation_exergy_factor_c(rec.source_c, rec.sink_c)
    elif method == "fuel.reference_factor.v1":
        rec.fx = fuel_lookup_exergy_factor(rec.carrier, rec.energy_basis)
    elif method == "chemical.ratio.declared_basis.v1":
        params = rec.parsed_transform_params()
        if "chemical_exergy" in params and "energy_basis_value" in params:
            rec.fx = float(params["chemical_exergy"]) / float(
                params["energy_basis_value"]
            )
        elif rec.fx is None:
            raise ValueError(
                f"{rec.record_id}: chemical.ratio.declared_basis.v1 requires transform_params or fx"
            )

    if rec.energy_mwh is not None and rec.fx is not None:
        rec.accessible_exergy_mwh = rec.energy_mwh * rec.fx
    elif rec.fx is None:
        rec.accessible_exergy_mwh = None

    rec.notation = format_notation(rec)
    rec.plain_gloss = format_plain_gloss(rec)
    return rec
