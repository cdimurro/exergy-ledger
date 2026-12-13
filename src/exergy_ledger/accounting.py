"""Accounting contract v1: one job, three prices.

Every comparison keeps three denominators - what I buy, what reaches the job,
what the job costs - and states its scope and evidence label. Missing evidence
is withheld with a reason, never filled with an assumed value, and no result
implies that a trade took place.

This module is the public entry point; the calculations live in
_accounting_core, _accounting_service and _accounting_cases to keep each file
small.
"""

from __future__ import annotations

from typing import Any, Mapping

from ._accounting_cases import (
    evaluate_replacement_decision,
    evaluate_stranded_heat_pricing,
    option_case,
)
from ._accounting_core import (
    EVIDENCE_LABELS,
    MONTHS_PER_YEAR,
    SCOPES,
    capacity,
    crf,
    evidence_label,
    money,
    npv,
    payback,
    price,
    withheld,
)
from ._accounting_service import break_even_input_price, compute_fuel_to_service_cost

__all__ = [
    "EVIDENCE_LABELS",
    "MONTHS_PER_YEAR",
    "SCOPES",
    "break_even_input_price",
    "capacity",
    "compare_service_compatibility",
    "compute_fuel_to_service_cost",
    "crf",
    "evaluate_replacement_decision",
    "evaluate_stranded_heat_pricing",
    "evidence_label",
    "money",
    "npv",
    "option_case",
    "payback",
    "price",
    "withheld",
]


def compare_service_compatibility(
    service_a: Mapping[str, Any], service_b: Mapping[str, Any]
) -> dict[str, Any]:
    """Guard against comparing costs of different services as identical jobs."""

    def key(service: Mapping[str, Any]) -> tuple[str, Any, Any]:
        return (
            str(service.get("service", "")).strip().lower(),
            service.get("quality"),
            service.get("delivery"),
        )

    name_a, name_b = key(service_a), key(service_b)
    compatible = name_a == name_b and bool(name_a[0])
    return {
        "comparable": compatible,
        "service_a": name_a[0],
        "service_b": name_b[0],
        "reason": (
            "Same service, quality and delivery point"
            if compatible
            else "Different services: their unit costs are not the same job"
        ),
        "cost_per_unit_a": service_a.get("cost_per_unit"),
        "cost_per_unit_b": service_b.get("cost_per_unit"),
    }
