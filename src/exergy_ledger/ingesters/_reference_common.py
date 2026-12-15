"""Shared record builder and steam helper for physical reference chains."""

from __future__ import annotations

import json
from datetime import date

from ..constants import CANONICAL_T0_C, KELVIN_OFFSET
from ..models import LedgerRecord
from ..quality import compute_quality

_RETRIEVED = date.today().isoformat()


def _saturated_steam_temp_c(pressure_bar_abs: float) -> tuple[float, str]:
    """Compute exact saturated steam temperature via CoolProp IAPWS-95 when installed."""
    try:
        from CoolProp.CoolProp import PropsSI

        t_k = float(PropsSI("T", "P", pressure_bar_abs * 1e5, "Q", 1.0, "Water"))
        return round(t_k - KELVIN_OFFSET, 4), "tsat-from-pressure@coolprop-iapws95"
    except Exception:
        # Exact IAPWS-95 reference value for 11.01325 bar abs (10 bar gauge).
        if abs(pressure_bar_abs - 11.01325) < 1e-3:
            return 184.1303, "tsat-from-pressure@iapws95-ref-table"
        raise ValueError(
            f"CoolProp required to compute Tsat for pressure={pressure_bar_abs} bar abs"
        )


def _base(
    record_id: str,
    chain_id: str,
    stage: str,
    *,
    sector_code: str = "17",
    end_use: str = "process_heat",
    stream_type: str,
    carrier: str,
    energy_basis: str = "NA",
    primary_equivalence_method: str | None = None,
    device_type: str | None = None,
    energy_value: float | None,
    energy_unit: str | None,
    source_c: float | None = None,
    source_c_min: float | None = None,
    source_c_max: float | None = None,
    return_c: float | None = None,
    sink_c: float | None = CANONICAL_T0_C,
    cold_service_c: float | None = None,
    ambient_sink_c: float | None = None,
    pressure_bar_abs: float | None = None,
    phase: str | None = None,
    temperature_basis: str | None = None,
    boundary_type: str = "device_outlet",
    boundary_note: str | None = None,
    exergy_method_id: str,
    accessible_exergy_mwh: float | None = None,
    fidelity_tier: str = "F2",
    evidence_class: str = "Derived",
    source_record_ref: str,
    transform_id: str,
    transform_params: dict | None = None,
) -> LedgerRecord:
    rec = LedgerRecord(
        record_id=record_id,
        chain_id=chain_id,
        stage=stage,
        geo_code="REF",
        geo_scheme="reference",
        sector_code=sector_code,
        sector_scheme="ISIC4",
        end_use=end_use,
        period_start="2024-01-01",
        period_end="2024-12-31",
        stream_type=stream_type,
        carrier=carrier,
        energy_basis=energy_basis,
        primary_equivalence_method=primary_equivalence_method,
        device_type=device_type,
        energy_value=energy_value,
        energy_unit=energy_unit,
        source_c=source_c,
        source_c_min=source_c_min,
        source_c_max=source_c_max,
        return_c=return_c,
        sink_c=sink_c,
        cold_service_c=cold_service_c,
        ambient_sink_c=ambient_sink_c,
        pressure_bar_abs=pressure_bar_abs,
        phase=phase,
        temperature_basis=temperature_basis,
        boundary_type=boundary_type,
        boundary_note=boundary_note,
        operating_basis="reference_physical",
        exergy_method_id=exergy_method_id,
        accessible_exergy_mwh=accessible_exergy_mwh,
        fidelity_tier=fidelity_tier,
        evidence_class=evidence_class,
        source_id="SRC-REF-PHYSICS",
        source_record_ref=source_record_ref,
        source_value=energy_value,
        source_unit=energy_unit.split("_", 1)[0] if energy_unit else None,
        source_label="Deterministic physical reference calculation",
        transform_id=transform_id,
        transform_params=json.dumps(transform_params, sort_keys=True)
        if transform_params
        else None,
        license="CC0-1.0",
        redistributable="Y",
        retrieved_date=_RETRIEVED,
        data_quality_flag="reference_calculation",
    )
    return compute_quality(rec)
