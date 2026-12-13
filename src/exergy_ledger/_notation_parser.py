"""Tolerant parser and verifier for Exergy Ledger self-verifying notation.

Accepts both canonical strings (e.g. ``1 MWh_th, fx = 0.170 [Th = 80 C, T0 = 20 C]``)
and common human/Unicode variants (e.g. ``1 MWh, fx = 0.17 [Th = 80 °C, T0 = 20 °C]``,
``f_x``, ``T_h``, ``≥``, ``–``, ``MWh(th)``, ``MWh th``, Kelvin inputs, or semicolon
separators) while preserving strict thermodynamic verification and distinguishing
explicit thermal/carrier qualifiers (``MWh_th`` -> ``energy_form="thermal"``) from
unqualified units (``MWh`` -> ``energy_form="unspecified"``).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .constants import KELVIN_OFFSET, T_SUN_K

_KNOWN_BASE_UNITS = (
    "MMBtu",
    "MWh",
    "kWh",
    "GWh",
    "TWh",
    "Wh",
    "ktoe",
    "Mtoe",
    "toe",
    "PJ",
    "TJ",
    "GJ",
    "MJ",
    "kJ",
    "J",
    "Btu",
    "therm",
    "therms",
    "kcal",
    "cal",
)
_BASE_UNIT_RE = re.compile(
    r"^(?P<base>" + "|".join(_KNOWN_BASE_UNITS) + r")"
    r"(?:(?:[_\-\s]+|\()(?P<qual>[A-Za-z0-9_/\-]+)\)?)?$",
    re.IGNORECASE,
)
_COMPACT_QUAL_RE = re.compile(
    r"^(?P<base>TWh|GWh|MWh|kWh|Wh|PJ|TJ|GJ|MJ|kJ|MMBtu|ktoe|Mtoe|toe)"
    r"(?P<qual>th|thermal|heat|el|elec|e|ex|cooling|cool|solar|mech|work|fuel|hhv|lhv)$",
    re.IGNORECASE,
)

_THERMAL_QUALS = frozenset({"th", "thermal", "heat"})
_ELECTRIC_QUALS = frozenset({"e", "el", "elec", "electric", "electricity"})
_EXERGY_QUALS = frozenset({"ex", "exergy"})
_COOLING_QUALS = frozenset({"cool", "cooling", "cold", "chilled"})
_SOLAR_QUALS = frozenset({"solar", "rad", "radiation"})
_MECH_QUALS = frozenset({"mech", "mechanical", "work", "shaft"})
_FUEL_TOKENS = frozenset(
    {"hhv", "lhv", "fuel", "ng", "gas", "coal", "diesel", "crude", "oil", "bio"}
)


def classify_energy_unit(unit: str) -> tuple[str, str]:
    """Return ``(base_unit, energy_form)`` without guessing when unqualified.

    - ``"MWh"`` -> ``("MWh", "unspecified")``
    - ``"MWh_th"``, ``"MWh th"``, ``"MWh(th)"``, ``"MWh-th"`` -> ``("MWh", "thermal")``
    - ``"MWh_e"`` -> ``("MWh", "electricity")``
    - ``"MMBtu_HHV_NG"`` -> ``("MMBtu", "fuel")``
    """
    cleaned = re.sub(r"\s+", " ", unit.strip())
    m = _BASE_UNIT_RE.match(cleaned) or _COMPACT_QUAL_RE.match(cleaned)
    if not m:
        return cleaned, "unspecified"
    base = m.group("base")
    qual = (m.group("qual") or "").strip().lower()
    if not qual:
        return base, "unspecified"
    tokens = [tok for tok in re.split(r"[_\-\s/]+", qual) if tok]
    if any(tok in _SOLAR_QUALS for tok in tokens):
        return base, "solar"
    if any(tok in _COOLING_QUALS for tok in tokens):
        return base, "cooling"
    if any(tok in _THERMAL_QUALS for tok in tokens):
        return base, "thermal"
    if any(tok in _EXERGY_QUALS for tok in tokens):
        return base, "exergy"
    if any(tok in _ELECTRIC_QUALS for tok in tokens):
        return base, "electricity"
    if any(tok in _MECH_QUALS for tok in tokens):
        return base, "mechanical"
    if any(tok in _FUEL_TOKENS for tok in tokens):
        return base, "fuel"
    return base, "unspecified"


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
    base_unit: str = ""
    energy_form: str = "unspecified"


def _normalize_text(raw: str) -> str:
    text = raw.replace("\u00a0", " ").strip()
    text = text.replace("≥", ">=").replace("≤", "<=")
    text = text.replace("℃", "°C").replace("≈", "=").replace("~=", "=")
    text = re.sub(r"[–—−]", "-", text)
    text = re.sub(r"\s+", " ", text)
    return text


def _split_state_bracket(text: str) -> tuple[str, str]:
    """Extract trailing ``[...]`` or state ``(...)`` block from normalized notation."""
    if m := re.search(r"\[([^\]]+)\]\s*$", text):
        return text[: m.start()].strip(), m.group(1).strip()
    if m := re.search(r"\(([^)]*(?:=|>)[^)]*)\)\s*$", text):
        return text[: m.start()].strip(), m.group(1).strip()
    return text, ""


def _parse_temp_c(value_str: str, unit_str: str | None) -> float:
    val = float(value_str)
    if unit_str and unit_str.strip().upper() == "K":
        return val - KELVIN_OFFSET
    return val


_NUM = r"-?\d+(?:\.\d+)?"
_TEMP_UNIT = r"(?:°\s*C|deg\s*C|C|K)"
_RANGE_SEP = r"(?:\s*-\s*|\s+to\s+|\s*\.\.\s*)"

_HOT_KEY = r"(?:T_?(?:h|hot|source|s|supply))"
_RET_KEY = r"(?:T_?(?:r|return))"
_COLD_KEY = r"(?:T_?(?:cold|c))"
_T0_KEY = r"(?:T_?(?:0|amb|sink|ref))"

_QTY_UNIT_PREFIX = (
    r"^\s*(?P<qty>\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)\s*"
    r"(?P<unit>[A-Za-z][A-Za-z0-9_/\-]*(?:\s*\([A-Za-z0-9_/\-]+\)|\s+(?:th|thermal|heat|e|el|elec|ex|cooling|cool|solar|mech|work|fuel|HHV|LHV))?)"
    r"(?:\s*[,;|]\s*|\s+)"
)
_FX_LABEL = r"f_?x\s*"

_RANGE_HEAD_RE = re.compile(
    _QTY_UNIT_PREFIX
    + _FX_LABEL
    + r"(?:=|:)\s*(?P<fx_lo>\d+(?:\.\d+)?)"
    + _RANGE_SEP
    + r"(?P<fx_hi>\d+(?:\.\d+)?)\s*$",
    re.IGNORECASE,
)
_OPEN_HEAD_RE = re.compile(
    _QTY_UNIT_PREFIX + _FX_LABEL + r">=\s*(?P<fx_lo>\d+(?:\.\d+)?)\s*$",
    re.IGNORECASE,
)
_POINT_HEAD_RE = re.compile(
    _QTY_UNIT_PREFIX + _FX_LABEL + r"(?:=|:)\s*(?P<fx>\d+(?:\.\d+)?)\s*$",
    re.IGNORECASE,
)

_T_RANGE_RE = re.compile(
    rf"\b{_HOT_KEY}\s*(?:=|:)\s*(?P<lo>{_NUM})\s*(?P<u1>{_TEMP_UNIT})?"
    rf"{_RANGE_SEP}(?P<hi>{_NUM})\s*(?P<u2>{_TEMP_UNIT})\b",
    re.IGNORECASE,
)
_T_OPEN_RE = re.compile(
    rf"\b{_HOT_KEY}\s*>=?\s*(?P<lo>{_NUM})\s*(?P<u>{_TEMP_UNIT})\b",
    re.IGNORECASE,
)
_TH_RE = re.compile(
    rf"\b{_HOT_KEY}\s*(?:=|:)\s*(?P<v>{_NUM})\s*(?P<u>{_TEMP_UNIT})\b",
    re.IGNORECASE,
)
_TR_RE = re.compile(
    rf"\b{_RET_KEY}\s*(?:=|:)\s*(?P<v>{_NUM})\s*(?P<u>{_TEMP_UNIT})\b",
    re.IGNORECASE,
)
_TC_RE = re.compile(
    rf"\b{_COLD_KEY}\s*(?:=|:)\s*(?P<v>{_NUM})\s*(?P<u>{_TEMP_UNIT})\b",
    re.IGNORECASE,
)
_T0_RE = re.compile(
    rf"\b{_T0_KEY}\s*(?:=|:)\s*(?P<v>{_NUM})\s*(?P<u>{_TEMP_UNIT})\b",
    re.IGNORECASE,
)


def parse_ledger_notation(text: str) -> ParsedLedgerNotation:
    """Parse point, bounded range, or open-ended >= Exergy Ledger notation."""
    norm = _normalize_text(text)
    head, bracket = _split_state_bracket(norm)
    t0_m = _T0_RE.search(bracket)
    sink_c = _parse_temp_c(t0_m.group("v"), t0_m.group("u")) if t0_m else None

    if m := _RANGE_HEAD_RE.match(head):
        unit = m.group("unit").strip()
        base_unit, energy_form = classify_energy_unit(unit)
        t_range = _T_RANGE_RE.search(bracket)
        lo_c = (
            _parse_temp_c(
                t_range.group("lo"), t_range.group("u1") or t_range.group("u2")
            )
            if t_range
            else None
        )
        hi_c = (
            _parse_temp_c(t_range.group("hi"), t_range.group("u2")) if t_range else None
        )
        return ParsedLedgerNotation(
            quantity=float(m.group("qty").replace(",", "")),
            unit=unit,
            kind="range",
            fx_low=float(m.group("fx_lo")),
            fx_high=float(m.group("fx_hi")),
            source_c_min=lo_c,
            source_c_max=hi_c,
            sink_c=sink_c,
            base_unit=base_unit,
            energy_form=energy_form,
        )

    if m := _OPEN_HEAD_RE.match(head):
        unit = m.group("unit").strip()
        base_unit, energy_form = classify_energy_unit(unit)
        t_open = _T_OPEN_RE.search(bracket)
        return ParsedLedgerNotation(
            quantity=float(m.group("qty").replace(",", "")),
            unit=unit,
            kind="open_lower",
            fx_low=float(m.group("fx_lo")),
            source_c_min=(
                _parse_temp_c(t_open.group("lo"), t_open.group("u")) if t_open else None
            ),
            sink_c=sink_c,
            base_unit=base_unit,
            energy_form=energy_form,
        )

    if m := _POINT_HEAD_RE.match(head):
        unit = m.group("unit").strip()
        base_unit, energy_form = classify_energy_unit(unit)
        t_range = _T_RANGE_RE.search(bracket)
        th_m = None if t_range else _TH_RE.search(bracket)
        tr_m = _TR_RE.search(bracket)
        tc_m = _TC_RE.search(bracket)
        return ParsedLedgerNotation(
            quantity=float(m.group("qty").replace(",", "")),
            unit=unit,
            kind="point",
            fx=float(m.group("fx")),
            source_c=_parse_temp_c(th_m.group("v"), th_m.group("u")) if th_m else None,
            source_c_min=(
                _parse_temp_c(
                    t_range.group("lo"), t_range.group("u1") or t_range.group("u2")
                )
                if t_range
                else None
            ),
            source_c_max=(
                _parse_temp_c(t_range.group("hi"), t_range.group("u2"))
                if t_range
                else None
            ),
            return_c=_parse_temp_c(tr_m.group("v"), tr_m.group("u")) if tr_m else None,
            cold_service_c=(
                _parse_temp_c(tc_m.group("v"), tc_m.group("u")) if tc_m else None
            ),
            sink_c=sink_c,
            base_unit=base_unit,
            energy_form=energy_form,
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
    if p.source_c_min is not None and p.source_c_max is not None:
        lo = 1.0 - t0 / (p.source_c_min + KELVIN_OFFSET)
        hi = 1.0 - t0 / (p.source_c_max + KELVIN_OFFSET)
        return (
            False,
            f"scalar fx = {p.fx:.3f} cannot represent bounded interval [{lo:.3f}, {hi:.3f}]",
        )
    if p.energy_form == "solar" or "_solar" in p.unit.lower():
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
