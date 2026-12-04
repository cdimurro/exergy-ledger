"""Layer-4 self-verifying notation formatter, range parser, and plain-language gloss."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from .constants import CHEMICAL_REF_C, KELVIN_OFFSET, T_SUN_K
from .models import LedgerRecord


def _fmt_num(value: float) -> str:
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:g}"


def _fmt_qty(value: float) -> str:
    if abs(value - round(value)) < 1e-6:
        return f"{int(round(value)):,}"
    if abs(value) >= 100.0:
        return f"{value:,.1f}"
    return f"{value:,.2f}"


def _fmt_work(value: float) -> str:
    if abs(value) >= 100.0:
        return f"{value:,.1f}"
    if abs(value) >= 1.0:
        return f"{value:,.2f}"
    return f"{value:,.3f}".rstrip("0").rstrip(".") or "0"


def format_notation(rec: LedgerRecord) -> str | None:
    """Format canonical self-verifying notation aligned with quantity-and-quality."""
    if (
        rec.exergy_method_id == "applied.exergy_only.v1"
        and rec.accessible_exergy_mwh is not None
    ):
        return f"{_fmt_num(rec.accessible_exergy_mwh)} MWh_ex [applied exergy only]"

    if rec.energy_value is None or not rec.energy_unit:
        return None

    qty_str = f"{_fmt_num(rec.energy_value)} {rec.energy_unit}"

    if rec.primary_equivalence_method == "substitution":
        return f"{qty_str} [substitution primary equivalent; fx not applicable]"

    if rec.exergy_method_id == "not_computed.f0.v1":
        return (
            f"{qty_str} [F0 quantity only; temperature or carrier quality not stated]"
        )

    if rec.fx_low is not None and rec.fx_high is None and rec.fx_high_open:
        if rec.source_c_min is not None and rec.sink_c is not None:
            return (
                f"{qty_str}, fx >= {rec.fx_low:.2f} "
                f"[Th > {_fmt_num(rec.source_c_min)} C, T0 = {_fmt_num(rec.sink_c)} C]"
            )
        return f"{qty_str}, fx >= {rec.fx_low:.2f}"

    if rec.fx_low is not None and rec.fx_high is not None:
        if (
            rec.source_c_min is not None
            and rec.source_c_max is not None
            and rec.sink_c is not None
        ):
            return (
                f"{qty_str}, fx = {rec.fx_low:.2f}-{rec.fx_high:.2f} "
                f"[Th = {_fmt_num(rec.source_c_min)}-{_fmt_num(rec.source_c_max)} C, "
                f"T0 = {_fmt_num(rec.sink_c)} C]"
            )
        return f"{qty_str}, fx = {rec.fx_low:.2f}-{rec.fx_high:.2f}"

    if rec.fx is None:
        return None

    base = f"{qty_str}, fx = {rec.fx:.3f}"

    if rec.source_c is not None and rec.return_c is not None and rec.sink_c is not None:
        return (
            f"{base} [Ts = {_fmt_num(rec.source_c)} C, "
            f"Tr = {_fmt_num(rec.return_c)} C, T0 = {_fmt_num(rec.sink_c)} C]"
        )

    if rec.source_c is not None and rec.sink_c is not None:
        return (
            f"{base} [Th = {_fmt_num(rec.source_c)} C, T0 = {_fmt_num(rec.sink_c)} C]"
        )

    if rec.cold_service_c is not None and rec.ambient_sink_c is not None:
        return (
            f"{base} [Tcold = {_fmt_num(rec.cold_service_c)} C, "
            f"T0 = {_fmt_num(rec.ambient_sink_c)} C]"
        )

    if rec.exergy_method_id == "solar.petela.v1" and rec.sink_c is not None:
        return f"{base} [T0 = {_fmt_num(rec.sink_c)} C]"

    if rec.stream_type == "fuel" and rec.energy_basis in {"HHV", "LHV"}:
        return f"{base} [basis = {rec.energy_basis}, T_chem = {_fmt_num(CHEMICAL_REF_C)} C]"

    return base


def _carrier_phrase(rec: LedgerRecord) -> str:
    names = {
        "heat_unspecified": "heat",
        "hot_water": "hot-water heat",
        "steam": "steam heat",
        "district_heat": "district heat",
        "chilled_water": "cooling",
        "natural_gas": "natural gas",
        "methane": "methane",
        "electricity": "electricity",
        "fuel_unspecified": "unspecified fuel",
    }
    return names.get(rec.carrier, rec.carrier.replace("_", " "))


def format_plain_gloss(rec: LedgerRecord) -> str | None:
    """Produce a plain-language one-sentence electricity-equivalent work explanation."""
    if (
        rec.exergy_method_id == "applied.exergy_only.v1"
        and rec.accessible_exergy_mwh is not None
    ):
        return (
            f"{_fmt_work(rec.accessible_exergy_mwh)} MWh of applied exergy is transferred "
            "directly to the end-use task (applied energy quantity is not applicable)."
        )
    if rec.energy_mwh is None:
        return None
    qty = _fmt_qty(rec.energy_mwh)
    phrase = _carrier_phrase(rec)
    t0 = _fmt_num(rec.sink_c if rec.sink_c is not None else 20.0)

    if rec.primary_equivalence_method == "substitution":
        return (
            f"{qty} MWh is a counterfactual substitution primary equivalent "
            "(exergy factor intentionally omitted)."
        )
    if rec.fx_low is not None and rec.fx_high_open:
        ex_low = _fmt_work(rec.accessible_exergy_mwh_low or 0.0)
        return (
            f"{qty} MWh of >{_fmt_num(rec.source_c_min or 0.0)} °C {phrase} can do at least "
            f"the work of {ex_low} MWh of electricity (fx >= {rec.fx_low:.2f} at T0 = {t0} °C)."
        )
    if rec.fx_low is not None and rec.fx_high is not None:
        ex_lo = _fmt_work(rec.accessible_exergy_mwh_low or 0.0)
        ex_hi = _fmt_work(rec.accessible_exergy_mwh_high or 0.0)
        return (
            f"{qty} MWh of {_fmt_num(rec.source_c_min or 0.0)}–"
            f"{_fmt_num(rec.source_c_max or 0.0)} °C {phrase} can do at most the work of "
            f"{ex_lo}–{ex_hi} MWh of electricity (fx = {rec.fx_low:.2f}–{rec.fx_high:.2f} at T0 = {t0} °C)."
        )
    if rec.fx is not None and rec.accessible_exergy_mwh is not None:
        ex = _fmt_work(rec.accessible_exergy_mwh)
        if rec.stream_type == "electricity":
            return (
                f"{qty} MWh of electricity is pure work potential and can do {ex} MWh "
                "of electrical work (fx = 1.000)."
            )
        if rec.stream_type == "cooling" and rec.cold_service_c is not None:
            amb = _fmt_num(
                rec.ambient_sink_c if rec.ambient_sink_c is not None else 20.0
            )
            return (
                f"{qty} MWh of {_fmt_num(rec.cold_service_c)} °C cooling requires at least "
                f"{ex} MWh of electricity to pump heat to {amb} °C ambient (fx = {rec.fx:.3f})."
            )
        if rec.stream_type == "fuel":
            basis = f" {rec.energy_basis}" if rec.energy_basis in {"HHV", "LHV"} else ""
            return (
                f"{qty} MWh ({basis.strip() or 'chemical'}) of {phrase} can do at most the work of "
                f"{ex} MWh of electricity (fx = {rec.fx:.3f}, 25 °C chemical basis)."
            )
        if rec.source_c is not None and rec.return_c is not None:
            return (
                f"{qty} MWh of {_fmt_num(rec.source_c)}→{_fmt_num(rec.return_c)} °C {phrase} "
                f"can do at most the work of {ex} MWh of electricity (fx = {rec.fx:.3f} at T0 = {t0} °C)."
            )
        if rec.source_c is not None:
            return (
                f"{qty} MWh of {_fmt_num(rec.source_c)} °C {phrase} can do at most the work of "
                f"{ex} MWh of electricity (fx = {rec.fx:.3f} at T0 = {t0} °C)."
            )
        return (
            f"{qty} MWh of {phrase} can do at most the work of {ex} MWh of electricity "
            f"(fx = {rec.fx:.3f})."
        )
    return (
        f"{qty} MWh of {phrase} has no stated temperature or state detail (F0), "
        "so its electricity-equivalent work potential is unknown."
    )


def explain_distinguishability(rec: LedgerRecord) -> dict[str, Any]:
    """Summarize the physical disequilibrium behind fx (via quantity_quality when scalar)."""
    if rec.fx is None:
        return {
            "status": "unknown_f0" if rec.fx_low is None else "bounded_interval",
            "basis": (
                "temperature_interval"
                if rec.fx_low is not None
                else "missing_physical_state"
            ),
            "source_state": {
                "source_c_min": rec.source_c_min,
                "source_c_max": rec.source_c_max,
                "carrier": rec.carrier,
            },
            "reference_state": {"sink_c": rec.sink_c},
            "plain_gloss": rec.plain_gloss or format_plain_gloss(rec),
        }
    try:
        from quantity_quality import QuantityQualityRecord, assess_distinguishability

        method_map = {
            "electricity.work_equivalent.v1": "electricity",
            "mechanical.work_equivalent.v1": "mechanical",
            "thermal.carnot.constant_temperature.v1": "thermal",
            "thermal.phase_change.constant_temperature.v1": "thermal",
            "thermal.sensible.integrated.v1": "thermal",
            "cooling.minimum_work.constant_temperature.v1": "cooling",
            "fuel.reference_factor.v1": "fuel",
            "solar.petela.v1": "solar",
        }
        qq_rec = QuantityQualityRecord(
            quantity=float(rec.energy_value or rec.energy_mwh or 1.0),
            unit=rec.energy_unit or "MWh",
            exergy_factor=float(rec.fx),
            method=method_map.get(rec.exergy_method_id, "other"),
            stream_type=rec.stream_type,
            source_c=rec.source_c,
            return_c=rec.return_c,
            sink_c=rec.sink_c,
            cold_service_c=rec.cold_service_c,
            ambient_sink_c=rec.ambient_sink_c,
            fuel=rec.carrier if rec.stream_type == "fuel" else None,
            energy_basis=rec.energy_basis if rec.energy_basis != "NA" else None,
            boundary=rec.boundary_type,
        )
        res = assess_distinguishability(qq_rec)
        return {
            "status": res.status,
            "basis": res.basis,
            "evidence": res.evidence,
            "source_state": res.source_state,
            "reference_state": res.reference_state,
            "difference": res.difference,
            "plain_gloss": rec.plain_gloss or format_plain_gloss(rec),
        }
    except Exception:
        return {
            "status": "distinguishable" if rec.fx > 0 else "indistinguishable",
            "basis": rec.exergy_method_id,
            "source_state": {"carrier": rec.carrier, "source_c": rec.source_c},
            "reference_state": {"sink_c": rec.sink_c},
            "plain_gloss": rec.plain_gloss or format_plain_gloss(rec),
        }


@dataclass(frozen=True)
class ParsedLedgerNotation:
    """Parsed representation of point, closed-range, or open-upper notation."""

    quantity: float
    unit: str
    kind: str  # "point" | "range" | "open_lower"
    fx: float | None = None
    fx_low: float | None = None
    fx_high: float | None = None
    source_c: float | None = None
    source_c_min: float | None = None
    source_c_max: float | None = None
    return_c: float | None = None
    cold_service_c: float | None = None
    sink_c: float | None = None


_POINT_RE = re.compile(
    r"^\s*(?P<qty>\d+(?:\.\d+)?)\s+(?P<unit>[A-Za-z0-9_]+)\s*,\s*"
    r"fx\s*=\s*(?P<fx>\d+(?:\.\d+)?)(?:\s*\[(?P<bracket>[^\]]+)\])?\s*$"
)
_RANGE_RE = re.compile(
    r"^\s*(?P<qty>\d+(?:\.\d+)?)\s+(?P<unit>[A-Za-z0-9_]+)\s*,\s*"
    r"fx\s*=\s*(?P<fx_lo>\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(?P<fx_hi>\d+(?:\.\d+)?)"
    r"(?:\s*\[(?P<bracket>[^\]]+)\])?\s*$"
)
_OPEN_RE = re.compile(
    r"^\s*(?P<qty>\d+(?:\.\d+)?)\s+(?P<unit>[A-Za-z0-9_]+)\s*,\s*"
    r"fx\s*>=\s*(?P<fx_lo>\d+(?:\.\d+)?)(?:\s*\[(?P<bracket>[^\]]+)\])?\s*$"
)


def parse_ledger_notation(text: str) -> ParsedLedgerNotation:
    """Parse point, bounded range, or open-ended >= Exergy Ledger notation."""
    if m := _RANGE_RE.match(text):
        bracket = m.group("bracket") or ""
        t_range = re.search(
            r"Th\s*=\s*(?P<lo>-?\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(?P<hi>-?\d+(?:\.\d+)?)\s*°?C",
            bracket,
        )
        t0_m = re.search(r"T0\s*=\s*(?P<t0>-?\d+(?:\.\d+)?)\s*°?C", bracket)
        return ParsedLedgerNotation(
            quantity=float(m.group("qty")),
            unit=m.group("unit"),
            kind="range",
            fx_low=float(m.group("fx_lo")),
            fx_high=float(m.group("fx_hi")),
            source_c_min=float(t_range.group("lo")) if t_range else None,
            source_c_max=float(t_range.group("hi")) if t_range else None,
            sink_c=float(t0_m.group("t0")) if t0_m else None,
        )

    if m := _OPEN_RE.match(text):
        bracket = m.group("bracket") or ""
        t_open = re.search(r"Th\s*>\s*(?P<lo>-?\d+(?:\.\d+)?)\s*°?C", bracket)
        t0_m = re.search(r"T0\s*=\s*(?P<t0>-?\d+(?:\.\d+)?)\s*°?C", bracket)
        return ParsedLedgerNotation(
            quantity=float(m.group("qty")),
            unit=m.group("unit"),
            kind="open_lower",
            fx_low=float(m.group("fx_lo")),
            source_c_min=float(t_open.group("lo")) if t_open else None,
            sink_c=float(t0_m.group("t0")) if t0_m else None,
        )

    if m := _POINT_RE.match(text):
        bracket = m.group("bracket") or ""
        th_m = re.search(r"T[hs]\s*=\s*(?P<th>-?\d+(?:\.\d+)?)\s*°?C", bracket)
        tr_m = re.search(r"Tr\s*=\s*(?P<tr>-?\d+(?:\.\d+)?)\s*°?C", bracket)
        tc_m = re.search(r"Tcold\s*=\s*(?P<tc>-?\d+(?:\.\d+)?)\s*°?C", bracket)
        t0_m = re.search(r"T0\s*=\s*(?P<t0>-?\d+(?:\.\d+)?)\s*°?C", bracket)
        return ParsedLedgerNotation(
            quantity=float(m.group("qty")),
            unit=m.group("unit"),
            kind="point",
            fx=float(m.group("fx")),
            source_c=float(th_m.group("th")) if th_m else None,
            return_c=float(tr_m.group("tr")) if tr_m else None,
            cold_service_c=float(tc_m.group("tc")) if tc_m else None,
            sink_c=float(t0_m.group("t0")) if t0_m else None,
        )

    raise ValueError(f"unrecognized Exergy Ledger notation: {text!r}")


def verify_ledger_notation(text: str, tolerance: float = 0.0055) -> tuple[bool, str]:
    """Independently re-derive and check fx or fx bounds directly from notation text."""
    p = parse_ledger_notation(text)
    if p.sink_c is None:
        return False, "notation declares no reference temperature T0"
    t0 = p.sink_c + KELVIN_OFFSET
    if p.kind == "range":
        if (
            p.source_c_min is None
            or p.source_c_max is None
            or p.fx_low is None
            or p.fx_high is None
        ):
            return False, "range notation missing Th bounds"
        lo = 1.0 - t0 / (p.source_c_min + KELVIN_OFFSET)
        hi = 1.0 - t0 / (p.source_c_max + KELVIN_OFFSET)
        ok = abs(lo - p.fx_low) <= tolerance and abs(hi - p.fx_high) <= tolerance
        return (
            ok,
            f"recomputed [{lo:.3f}, {hi:.3f}] vs stated [{p.fx_low:.2f}, {p.fx_high:.2f}]",
        )
    if p.kind == "open_lower":
        if p.source_c_min is None or p.fx_low is None:
            return False, "open notation missing lower Th bound"
        lo = 1.0 - t0 / (p.source_c_min + KELVIN_OFFSET)
        ok = abs(lo - p.fx_low) <= tolerance
        return ok, f"recomputed >= {lo:.3f} vs stated >= {p.fx_low:.2f}"
    assert p.fx is not None
    if "_solar" in p.unit.lower():
        r = t0 / T_SUN_K
        recomp = 1.0 - (4.0 / 3.0) * r + (1.0 / 3.0) * (r**4)
    elif p.cold_service_c is not None:
        recomp = t0 / (p.cold_service_c + KELVIN_OFFSET) - 1.0
    elif p.source_c is not None and p.return_c is not None:
        ts = p.source_c + KELVIN_OFFSET
        tr = p.return_c + KELVIN_OFFSET
        recomp = 1.0 - t0 * math.log(ts / tr) / (ts - tr)
    elif p.source_c is not None:
        recomp = 1.0 - t0 / (p.source_c + KELVIN_OFFSET)
    else:
        return False, "insufficient state variables in bracket to verify"
    ok = abs(recomp - p.fx) <= tolerance
    return ok, f"recomputed {recomp:.4f} vs stated {p.fx:.3f}"
