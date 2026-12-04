"""Temperature Resolver & Cited Temperature Dictionary (Barrier 2 solution).

Progressively resolves thermal physical states without inventing point temperatures:
1. Measured / setpoint temperatures (F2/F3)
2. Physics lookup: steam pressure -> IAPWS-IF97 saturation temperature (F2 Derived)
3. Nameplate fields: rated supply/return temperatures or steam pressure (F2/F3)
4. Cited Temperature Dictionary: bounded [min, max] ranges with citation (F1 Bounded)
5. Unknown inputs: F0 with widest honest [0, 1) thermal envelope & single next_question
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any

from .constants import ATM_BAR, CANONICAL_T0_C, KELVIN_OFFSET
from .models import LedgerRecord
from .notation import explain_distinguishability, format_notation, format_plain_gloss
from .quality import compute_quality

PSI_TO_BAR = 0.06894757293168361


@lru_cache(maxsize=1)
def _load_dictionary_raw() -> dict[str, Any]:
    path = Path(__file__).resolve().parent / "data" / "temperature_dictionary.json"
    return json.loads(path.read_text(encoding="utf-8"))


def load_temperature_dictionary() -> list[dict[str, Any]]:
    """Return all cited entries from the packaged Temperature Dictionary."""
    return list(_load_dictionary_raw()["entries"])


def steam_saturation_c_from_pressure(
    *,
    pressure_bar_abs: float | None = None,
    pressure_bar_gauge: float | None = None,
    pressure_psi_g: float | None = None,
) -> tuple[float, float, str]:
    """Compute water/steam saturation temperature (C) and absolute pressure (bar)."""
    if pressure_bar_abs is not None:
        p_abs = float(pressure_bar_abs)
    elif pressure_bar_gauge is not None:
        p_abs = float(pressure_bar_gauge) + ATM_BAR
    elif pressure_psi_g is not None:
        p_abs = float(pressure_psi_g) * PSI_TO_BAR + ATM_BAR
    else:
        raise ValueError(
            "Provide pressure_bar_abs, pressure_bar_gauge, or pressure_psi_g"
        )

    if not math.isfinite(p_abs) or p_abs <= 0.00611657 or p_abs > 220.64:
        raise ValueError(
            f"steam saturation requires 0.00612 < pressure_bar_abs <= 220.64, got {p_abs}"
        )

    from quantity_quality import steam_saturation_temperature_c

    t_c = steam_saturation_temperature_c(p_abs)
    if t_c is not None:
        return (
            round(float(t_c), 4),
            round(p_abs, 5),
            "IAPWS-IF97 Region 4 (quantity_quality)",
        )

    from CoolProp.CoolProp import PropsSI

    t_k = float(PropsSI("T", "P", p_abs * 1e5, "Q", 1.0, "Water"))
    return round(t_k - KELVIN_OFFSET, 4), round(p_abs, 5), "IAPWS-95 (CoolProp)"


def lookup_temperature_dictionary(
    *,
    process_key: str | None = None,
    end_use: str | None = None,
    sector_code: str | None = None,
    carrier: str | None = None,
) -> dict[str, Any] | None:
    """Match a structured process key, alias, end_use, or sector against the dictionary."""
    entries = load_temperature_dictionary()
    if process_key:
        q = process_key.strip().lower().replace("-", "_").replace(" ", "_")
        for entry in entries:
            if entry["process_id"] == q or q in [
                a.lower() for a in entry.get("aliases", [])
            ]:
                return entry
        for entry in entries:
            if q in entry["label"].lower() or any(
                q in a.lower() for a in entry.get("aliases", [])
            ):
                return entry

    best: tuple[int, dict[str, Any]] | None = None
    for entry in entries:
        score = 0
        if sector_code and sector_code in entry.get("sector_codes", []):
            score += 4
        if end_use and end_use in entry.get("end_uses", []):
            score += 3
        if (
            carrier
            and carrier != "heat_unspecified"
            and carrier in entry.get("carriers", [])
        ):
            score += 2
        if score >= 5 and (best is None or score > best[0]):
            best = (score, entry)
    if best is not None:
        return best[1]
    if end_use in {"space_heating", "water_heating", "cooling_refrigeration"}:
        for entry in entries:
            if end_use in entry.get("end_uses", []):
                return entry
    return None


def _next_question(
    *,
    fidelity_tier: str,
    carrier: str,
    stream_type: str,
    source_c: float | None,
    return_c: float | None,
    source_c_min: float | None,
    source_c_max: float | None,
    cold_service_c: float | None,
    ambient_sink_c: float | None,
) -> str | None:
    if fidelity_tier == "F0":
        if carrier == "steam":
            return "What is the operating steam pressure (bar gauge or bar abs) or header temperature (C)?"
        if stream_type == "cooling":
            return "What is the chilled-water or cold-service delivery temperature (C)?"
        return (
            "What is the equipment setpoint or operating temperature (C), "
            "or which specific process/end-use is this stream serving?"
        )
    if fidelity_tier == "F1" and (source_c_min is not None or source_c_max is not None):
        rng = (
            f">{source_c_min:g} C"
            if source_c_max is None
            else f"{source_c_min:g}-{source_c_max:g} C"
        )
        return (
            f"Do you have a nameplate temperature/pressure or operating setpoint (C) "
            f"to narrow the dictionary range ({rng}) to F2?"
        )
    if fidelity_tier == "F2":
        if (
            stream_type == "cooling"
            and cold_service_c is not None
            and ambient_sink_c is None
        ):
            return "What is the local ambient heat-rejection temperature (C)?"
        if (
            stream_type == "heat"
            and source_c is not None
            and return_c is None
            and carrier != "steam"
        ):
            return (
                "What is the loop return temperature (C) to upgrade from isothermal Carnot (F2) "
                "to integrated sensible log-mean (F3)?"
            )
    return None


def resolve_temperature_state(
    *,
    energy_mwh: float = 1.0,
    carrier: str = "heat_unspecified",
    stream_type: str | None = None,
    end_use: str = "process_heat",
    sector_code: str | None = None,
    sink_c: float = CANONICAL_T0_C,
    source_c: float | None = None,
    return_c: float | None = None,
    cold_service_c: float | None = None,
    ambient_sink_c: float | None = None,
    setpoint_c: float | None = None,
    pressure_bar_abs: float | None = None,
    pressure_bar_gauge: float | None = None,
    pressure_psi_g: float | None = None,
    nameplate_supply_c: float | None = None,
    nameplate_return_c: float | None = None,
    nameplate_pressure_bar_g: float | None = None,
    nameplate_pressure_bar_abs: float | None = None,
    process_key: str | None = None,
) -> dict[str, Any]:
    """Resolve thermal state across physics, nameplate, and dictionary tiers."""
    inferred_stream = stream_type or (
        "cooling" if carrier == "chilled_water" else "heat"
    )
    citation: str | None = None
    source_url: str | None = None
    resolution_method = "unresolved_f0"
    dict_entry: dict[str, Any] | None = None

    rec_kwargs: dict[str, Any] = {
        "record_id": "RESOLVE-PREVIEW",
        "chain_id": "RESOLVE-PREVIEW",
        "stage": "useful",
        "geo_code": "LOCAL",
        "sector_code": sector_code or "C",
        "end_use": end_use,
        "stream_type": inferred_stream,
        "carrier": carrier,
        "energy_value": float(energy_mwh),
        "energy_unit": "MWh_cooling" if inferred_stream == "cooling" else "MWh_th",
        "sink_c": float(sink_c),
    }

    # 1. Explicit cooling / measured / setpoint temperatures
    if inferred_stream == "cooling" and cold_service_c is not None:
        amb = float(ambient_sink_c if ambient_sink_c is not None else sink_c)
        rec_kwargs.update(
            {
                "cold_service_c": float(cold_service_c),
                "ambient_sink_c": amb,
                "temperature_basis": "measured",
                "exergy_method_id": "cooling.minimum_work.constant_temperature.v1",
                "fidelity_tier": "F2",
                "evidence_class": "Reported",
            }
        )
        resolution_method = "measured_cooling_temperature"
    elif source_c is not None or setpoint_c is not None:
        t_sup = float(source_c if source_c is not None else setpoint_c)
        t_basis = "measured" if source_c is not None else "setpoint"
        is_sens = return_c is not None
        rec_kwargs.update(
            {
                "source_c": t_sup,
                "return_c": float(return_c) if is_sens else None,
                "temperature_basis": t_basis,
                "exergy_method_id": (
                    "thermal.sensible.integrated.v1"
                    if is_sens
                    else "thermal.carnot.constant_temperature.v1"
                ),
                "fidelity_tier": "F3" if is_sens else "F2",
                "evidence_class": "Reported",
            }
        )
        resolution_method = f"{t_basis}_temperature"
    # 2. Steam pressure -> saturation temperature (IAPWS-IF97)
    elif any(
        v is not None for v in (pressure_bar_abs, pressure_bar_gauge, pressure_psi_g)
    ):
        t_sat, p_abs, ref_src = steam_saturation_c_from_pressure(
            pressure_bar_abs=pressure_bar_abs,
            pressure_bar_gauge=pressure_bar_gauge,
            pressure_psi_g=pressure_psi_g,
        )
        rec_kwargs.update(
            {
                "carrier": "steam" if carrier == "heat_unspecified" else carrier,
                "source_c": t_sat,
                "pressure_bar_abs": p_abs,
                "phase": "vapor",
                "temperature_basis": "physics_derived",
                "exergy_method_id": "thermal.phase_change.constant_temperature.v1",
                "fidelity_tier": "F2",
                "evidence_class": "Derived",
            }
        )
        resolution_method = "steam_pressure_to_saturation_temp"
        citation = ref_src
    # 3. Nameplate fields
    elif nameplate_supply_c is not None:
        is_sens = nameplate_return_c is not None
        rec_kwargs.update(
            {
                "source_c": float(nameplate_supply_c),
                "return_c": float(nameplate_return_c) if is_sens else None,
                "temperature_basis": "nameplate",
                "exergy_method_id": (
                    "thermal.sensible.integrated.v1"
                    if is_sens
                    else "thermal.carnot.constant_temperature.v1"
                ),
                "fidelity_tier": "F3" if is_sens else "F2",
                "evidence_class": "Reported",
            }
        )
        resolution_method = "nameplate_temperature"
    elif nameplate_pressure_bar_abs is not None or nameplate_pressure_bar_g is not None:
        t_sat, p_abs, ref_src = steam_saturation_c_from_pressure(
            pressure_bar_abs=nameplate_pressure_bar_abs,
            pressure_bar_gauge=nameplate_pressure_bar_g,
        )
        rec_kwargs.update(
            {
                "carrier": "steam" if carrier == "heat_unspecified" else carrier,
                "source_c": t_sat,
                "pressure_bar_abs": p_abs,
                "phase": "vapor",
                "temperature_basis": "nameplate",
                "exergy_method_id": "thermal.phase_change.constant_temperature.v1",
                "fidelity_tier": "F2",
                "evidence_class": "Derived",
            }
        )
        resolution_method = "nameplate_steam_pressure"
        citation = ref_src
    # 4. Cited Temperature Dictionary (bounded interval, never invents point value)
    elif (
        dict_entry := lookup_temperature_dictionary(
            process_key=process_key,
            end_use=end_use,
            sector_code=sector_code,
            carrier=carrier,
        )
    ) is not None:
        if dict_entry.get("stream_type") == "heat":
            rec_kwargs.update(
                {
                    "source_c_min": dict_entry["temp_c_min"],
                    "source_c_max": dict_entry["temp_c_max"],
                    "temperature_basis": "dictionary_range",
                    "exergy_method_id": "thermal.carnot.constant_temperature.v1",
                    "fidelity_tier": "F1",
                    "evidence_class": "Bounded",
                }
            )
            resolution_method = "cited_temperature_dictionary"
            citation = dict_entry["citation"]
            source_url = dict_entry.get("source_url")
        else:
            from .quality import cooling_exergy_factor_c

            amb = float(ambient_sink_c if ambient_sink_c is not None else sink_c)
            t_lo = float(dict_entry["temp_c_min"])
            t_hi = float(dict_entry["temp_c_max"])
            fx_lo = cooling_exergy_factor_c(t_hi, amb) if t_hi < amb else 0.0
            fx_hi = cooling_exergy_factor_c(t_lo, amb) if t_lo < amb else 0.0
            ex_lo = float(energy_mwh) * fx_lo
            ex_hi = float(energy_mwh) * fx_hi
            return {
                "ok": True,
                "resolution_method": "cited_temperature_dictionary",
                "fidelity_tier": "F1",
                "evidence_class": "Bounded",
                "temperature_basis": "dictionary_range",
                "energy_mwh": float(energy_mwh),
                "sink_c": amb,
                "source_c": None,
                "source_c_min": t_lo,
                "source_c_max": t_hi,
                "return_c": None,
                "cold_service_c": None,
                "pressure_bar_abs": None,
                "fx": None,
                "fx_low": fx_lo,
                "fx_high": fx_hi,
                "fx_high_open": False,
                "accessible_exergy_mwh": None,
                "accessible_exergy_mwh_low": ex_lo,
                "accessible_exergy_mwh_high": ex_hi,
                "notation": f"{float(energy_mwh):g} MWh_cooling, fx = {fx_lo:.3f}-{fx_hi:.3f} [Tcold = {t_lo:g}-{t_hi:g} C, T0 = {amb:g} C]",
                "plain_gloss": (
                    f"{float(energy_mwh):,.2f} MWh of {t_lo:g}–{t_hi:g} °C cooling requires at least "
                    f"{ex_lo:,.3f}–{ex_hi:,.3f} MWh of electricity to pump heat to {amb:g} °C ambient "
                    f"(fx = {fx_lo:.3f}–{fx_hi:.3f})."
                ),
                "distinguishability": {
                    "status": "bounded_interval",
                    "basis": "cooling_temperature_gradient_interval",
                    "source_state": {"cold_service_c_range": [t_lo, t_hi]},
                    "reference_state": {"ambient_sink_c": amb},
                },
                "citation": dict_entry["citation"],
                "source_url": dict_entry.get("source_url"),
                "dictionary_process_id": dict_entry["process_id"],
                "next_question": (
                    f"Do you have a chiller setpoint (C) to narrow the dictionary range "
                    f"({t_lo:g}-{t_hi:g} C) to F2?"
                ),
            }
    # 5. Unresolved F0 (never invents a point temperature)
    else:
        rec_kwargs.update(
            {
                "temperature_basis": "not_stated",
                "exergy_method_id": "not_computed.f0.v1",
                "fidelity_tier": "F0",
                "evidence_class": "Reported",
            }
        )

    rec = compute_quality(LedgerRecord(**rec_kwargs))
    notation = format_notation(rec)
    gloss = format_plain_gloss(rec)
    dist = explain_distinguishability(rec)
    question = _next_question(
        fidelity_tier=rec.fidelity_tier,
        carrier=rec.carrier,
        stream_type=rec.stream_type,
        source_c=rec.source_c,
        return_c=rec.return_c,
        source_c_min=rec.source_c_min,
        source_c_max=rec.source_c_max,
        cold_service_c=rec.cold_service_c,
        ambient_sink_c=ambient_sink_c,
    )

    out: dict[str, Any] = {
        "ok": True,
        "resolution_method": resolution_method,
        "fidelity_tier": rec.fidelity_tier,
        "evidence_class": rec.evidence_class,
        "temperature_basis": rec.temperature_basis,
        "energy_mwh": rec.energy_mwh,
        "sink_c": rec.sink_c,
        "source_c": rec.source_c,
        "source_c_min": rec.source_c_min,
        "source_c_max": rec.source_c_max,
        "return_c": rec.return_c,
        "cold_service_c": rec.cold_service_c,
        "pressure_bar_abs": rec.pressure_bar_abs,
        "fx": rec.fx,
        "fx_low": rec.fx_low,
        "fx_high": rec.fx_high,
        "fx_high_open": rec.fx_high_open,
        "accessible_exergy_mwh": rec.accessible_exergy_mwh,
        "accessible_exergy_mwh_low": rec.accessible_exergy_mwh_low,
        "accessible_exergy_mwh_high": rec.accessible_exergy_mwh_high,
        "notation": notation,
        "plain_gloss": gloss,
        "distinguishability": dist,
        "citation": citation,
        "source_url": source_url,
        "dictionary_process_id": dict_entry["process_id"] if dict_entry else None,
        "next_question": question,
    }
    if rec.fidelity_tier == "F0":
        out["widest_honest_bin"] = {
            "fx_low": 0.0,
            "fx_high": 1.0,
            "note": "No point temperature invented; physical heat fx is strictly in [0, 1).",
        }
    return out
