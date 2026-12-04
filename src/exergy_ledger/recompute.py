"""One-command dead-state (T0) recomputation for Layer-2 physical-state records."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Iterable, Mapping

from .models import LedgerRecord
from .quality import compute_quality

_THERMAL_RECOMPUTABLE_METHODS: frozenset[str] = frozenset(
    {
        "thermal.carnot.constant_temperature.v1",
        "thermal.phase_change.constant_temperature.v1",
        "thermal.sensible.integrated.v1",
        "solar.petela.v1",
        "radiation.petela.blackbody.v1",
    }
)


def recompute_record_t0(
    record: LedgerRecord,
    *,
    sink_c: float,
    update_cooling_ambient: bool = False,
) -> LedgerRecord:
    """Recompute Layer-3 quality and Layer-4 notation for a new reference T0 (C).

    Fuel chemical-exergy lookups retain their declared 25 C thermochemical basis,
    and electricity/mechanical streams remain fx = 1.0. For open/ambient-anchored
    lower thermal bins (such as '<100 C' marked lower_bound_is_ambient=true),
    source_c_min tracks the new T0 so fx_low stays 0.0 cleanly.
    """
    rec = replace(record)
    method = rec.exergy_method_id

    if method in _THERMAL_RECOMPUTABLE_METHODS:
        params = rec.parsed_transform_params()
        if rec.evidence_class == "Bounded":
            if params.get("lower_bound_is_ambient"):
                rec.source_c_min = sink_c
            elif rec.source_c_min is not None and rec.source_c_min < sink_c:
                # Clamp lower edge only if below new dead state; record note transparently.
                rec.source_c_min = sink_c
                params["clamped_min_to_t0"] = sink_c
                rec.transform_params = json.dumps(params, sort_keys=True)
            if rec.source_c_max is not None and rec.source_c_max < sink_c:
                raise ValueError(
                    f"{rec.record_id}: source_c_max ({rec.source_c_max} C) is below new T0 ({sink_c} C)"
                )
        elif rec.source_c is not None and rec.source_c < sink_c:
            raise ValueError(
                f"{rec.record_id}: source_c ({rec.source_c} C) is below new T0 ({sink_c} C)"
            )
        elif rec.return_c is not None and rec.return_c < sink_c:
            raise ValueError(
                f"{rec.record_id}: return_c ({rec.return_c} C) is below new T0 ({sink_c} C)"
            )
        rec.sink_c = float(sink_c)
        return compute_quality(rec)

    if (
        method == "cooling.minimum_work.constant_temperature.v1"
        and update_cooling_ambient
    ):
        if rec.cold_service_c is not None and rec.cold_service_c > sink_c:
            raise ValueError(
                f"{rec.record_id}: cold_service_c ({rec.cold_service_c} C) exceeds new ambient ({sink_c} C)"
            )
        rec.ambient_sink_c = float(sink_c)
        return compute_quality(rec)

    # Preserve non-thermal fx (electricity=1, fuel lookup at 25 C basis) while keeping
    # chain-level dead-state sink_c synchronized for V04 consistency when explicitly carried.
    if rec.sink_c is not None:
        rec.sink_c = float(sink_c)
    return compute_quality(rec)


def recompute_records_t0(
    records: Iterable[LedgerRecord],
    *,
    sink_c: float | None = None,
    geo_sink_map: Mapping[str, float] | None = None,
    update_cooling_ambient: bool = False,
) -> list[LedgerRecord]:
    """Recompute a collection of records to a uniform T0 or per-geography local T0 map."""
    if sink_c is None and not geo_sink_map:
        raise ValueError("provide either sink_c or geo_sink_map")
    output: list[LedgerRecord] = []
    for rec in records:
        target_t0 = (
            geo_sink_map[rec.geo_code]
            if geo_sink_map and rec.geo_code in geo_sink_map
            else sink_c
        )
        if target_t0 is None:
            output.append(compute_quality(rec))
        else:
            output.append(
                recompute_record_t0(
                    rec,
                    sink_c=target_t0,
                    update_cooling_ambient=update_cooling_ambient,
                )
            )
    return output
