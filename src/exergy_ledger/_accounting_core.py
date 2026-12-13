"""Shared vocabulary and financing primitives for the accounting contract.

The kernel's economics functions are used when installed; the stdlib formulas
below are their exact definitions so results never depend on the install.
"""

from __future__ import annotations

from typing import Any

try:  # optional monorepo kernel
    from exergy_imperative.economics import (
        capital_recovery_factor as _kernel_crf,
    )
    from exergy_imperative.economics import (
        net_present_value as _kernel_npv,
    )
    from exergy_imperative.economics import (
        simple_payback_period as _kernel_payback,
    )
except ImportError:  # pragma: no cover - depends on the install
    _kernel_crf = _kernel_npv = _kernel_payback = None

SCOPES = ("energy_charges_only", "operating_cost", "lifetime_cost")
EVIDENCE_LABELS = {
    "observed_transaction": "Observed transaction",
    "filed_tariff": "Filed tariff",
    "vendor_quote": "Vendor quote",
    "modeled_cost": "Modeled cost",
    "break_even_threshold": "Break-even threshold",
    "negotiated_range": "Negotiated range",
}
MONTHS_PER_YEAR = 12.0


def npv(rate: float, flows: list[float]) -> float:
    """Net present value with the first flow at time zero."""

    if _kernel_npv is not None:
        return float(_kernel_npv(rate, flows))
    return sum(value / (1.0 + rate) ** period for period, value in enumerate(flows))


def crf(rate: float, periods: int) -> float:
    """Capital recovery factor."""

    if _kernel_crf is not None:
        return float(_kernel_crf(rate, periods))
    if periods <= 0:
        raise ValueError("periods must be a positive integer")
    if rate == 0.0:
        return 1.0 / periods
    return rate / (1.0 - (1.0 + rate) ** -periods)


def payback(flows: list[float]) -> float | None:
    """Interpolated undiscounted payback in periods, or None when never recovered."""

    if _kernel_payback is not None:
        return _kernel_payback(flows)
    cumulative = flows[0]
    if cumulative >= 0.0:
        return 0.0
    for period, flow in enumerate(flows[1:], start=1):
        previous, cumulative = cumulative, cumulative + flow
        if cumulative >= 0.0 and flow > 0.0:
            return (period - 1) + (-previous / flow)
    return None


def money(value: float) -> str:
    return f"${value:,.2f}"


def price(value: float, unit: str) -> str:
    return f"${value:,.2f}/{unit}"


def withheld(reason: str, field: str | None) -> dict[str, Any]:
    return {
        "status": "withheld",
        "value": None,
        "display": None,
        "reason": reason,
        "missing_field": field,
    }


def evidence_label(evidence: str) -> str:
    if evidence not in EVIDENCE_LABELS:
        raise ValueError(
            f"unknown evidence label {evidence!r}; expected one of {sorted(EVIDENCE_LABELS)}"
        )
    return EVIDENCE_LABELS[evidence]


def capacity(
    required: float | None, offered: float | None, backup: float
) -> dict[str, Any]:
    """Firm-capacity test: an option that cannot meet peak duty is infeasible."""

    if required is None or offered is None:
        return {
            "status": "unverified",
            "feasible": None,
            "reason": "Peak duty and firm capacity are both required.",
        }
    firm = float(offered) + float(backup)
    feasible = float(required) <= firm
    return {
        "status": "feasible" if feasible else "infeasible",
        "feasible": feasible,
        "required_peak_kw": float(required),
        "offered_capacity_kw": float(offered),
        "confirmed_backup_kw": float(backup),
        "firm_capacity_kw": firm,
        "shortfall_kw": max(0.0, float(required) - firm),
    }
