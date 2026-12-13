"""Case B (replacement decision) and Case C (stranded heat) evaluations."""

from __future__ import annotations

from typing import Any

from ._accounting_core import (
    EVIDENCE_LABELS,
    capacity,
    money,
    npv,
    payback,
    price,
)


def option_case(
    *,
    baseline_cost: float,
    option_cost: float,
    annual_savings: float,
    years: int,
    discount_rate: float,
    required_peak_kw: float | None = None,
    offered_capacity_kw: float | None = None,
    confirmed_backup_kw: float = 0.0,
) -> dict[str, Any]:
    outlay = float(option_cost) - float(baseline_cost)
    flows = [-outlay] + [float(annual_savings)] * int(years)
    value = npv(discount_rate, flows)
    annuity = sum(
        1.0 / (1.0 + discount_rate) ** period for period in range(1, years + 1)
    )
    firm = capacity(required_peak_kw, offered_capacity_kw, confirmed_backup_kw)
    return {
        "incremental_outlay": outlay,
        "annual_savings": float(annual_savings),
        "simple_payback_years": payback(flows),
        "npv": value,
        "years": int(years),
        "discount_rate": float(discount_rate),
        # The bid ceiling is what the alternative may cost before its incremental
        # NPV turns negative, so it is anchored on the option's own price.
        "max_bid_at_zero_npv": float(option_cost) + value,
        "break_even_annual_savings": (outlay / annuity) if annuity else None,
        "capacity": firm,
        "feasible": firm["feasible"] is not False,
    }


def evaluate_replacement_decision(
    *,
    baseline_cost: float,
    option_cost: float,
    annual_savings: float,
    years: int = 5,
    discount_rate: float = 0.08,
    baseline_due_now: bool | None = True,
    deferral_years: int = 3,
    required_peak_kw: float | None = None,
    offered_capacity_kw: float | None = None,
    confirmed_backup_kw: float = 0.0,
    currency: str = "USD",
) -> dict[str, Any]:
    """Decide whether a higher-cost option earns its incremental outlay."""

    if years < 1:
        raise ValueError("years must be at least 1")
    case = option_case(
        baseline_cost=baseline_cost,
        option_cost=option_cost,
        annual_savings=annual_savings,
        years=years,
        discount_rate=discount_rate,
        required_peak_kw=required_peak_kw,
        offered_capacity_kw=offered_capacity_kw,
        confirmed_backup_kw=confirmed_backup_kw,
    )
    display = {
        "incremental_outlay": money(case["incremental_outlay"]),
        "simple_payback_years": (
            None
            if case["simple_payback_years"] is None
            else f"{case['simple_payback_years']:.1f} yr"
        ),
        "npv": money(case["npv"]),
        "max_bid": money(case["max_bid_at_zero_npv"]),
        "break_even_annual_savings": (
            None
            if case["break_even_annual_savings"] is None
            else money(case["break_even_annual_savings"])
        ),
    }
    result: dict[str, Any] = {
        "ok": True,
        "currency": currency,
        "objective": "incremental_npv",
        "evidence": "modeled_cost",
        "evidence_label": EVIDENCE_LABELS["modeled_cost"],
        "implies_observed_trade": False,
        "display": display,
    }
    if baseline_due_now is None:
        deferred = option_case(
            baseline_cost=0.0,
            option_cost=option_cost,
            annual_savings=float(annual_savings) * years,
            years=years,
            discount_rate=discount_rate,
            required_peak_kw=required_peak_kw,
            offered_capacity_kw=offered_capacity_kw,
            confirmed_backup_kw=confirmed_backup_kw,
        )
        deferred["note"] = (
            f"Baseline deferred {deferral_years} yr: its credit is not claimed until "
            "its date, asset life and terminal value are documented."
        )
        return {
            **result,
            "status": "conditional",
            "standalone": case,
            "deferred": deferred,
            "reason": "No documented proof the baseline purchase is due now",
        }
    if not baseline_due_now:
        case["note"] = (
            "Baseline is not required now, so no avoided-capital credit is claimed."
        )
    return {
        **result,
        "status": "feasible" if case["feasible"] else "infeasible",
        "case": case,
        "recommend": case["feasible"] and case["npv"] > 0.0,
    }


def evaluate_stranded_heat_pricing(
    *,
    coincident_extraction_mwh: float,
    upgrade_cop: float = 1.0,
    electricity_price_per_mwh: float = 0.0,
    network_loss_fraction: float = 0.0,
    buyer_avoidable_cost_per_mwh_th: float = 0.0,
    buyer_power_cost: float = 0.0,
    buyer_other_operating_cost: float = 0.0,
    annualized_network_and_equipment_cost: float = 0.0,
    supplier_net_incremental_cost: float = 0.0,
    transfer_price_per_source_mwh: float | None = None,
    route_cost_known: bool = True,
) -> dict[str, Any]:
    """Price heat at a source-side transfer meter between floor and ceiling."""

    source = float(coincident_extraction_mwh)
    base: dict[str, Any] = {
        "ok": True,
        "implies_observed_trade": False,
        "is_observed_trade": False,
        "evidence": "negotiated_range",
        "evidence_label": EVIDENCE_LABELS["negotiated_range"],
    }
    if source <= 0:
        return {
            **base,
            "status": "no_identified_use",
            "price_range": None,
            "reason": "No coincident extraction: no identified use, not a zero price",
        }
    if not route_cost_known:
        return {
            **base,
            "status": "conditional_threshold",
            "reason": "Route cost or time overlap unknown: threshold only, no terms",
            "missing_field": "route_cost",
        }
    if upgrade_cop <= 0:
        raise ValueError("upgrade_cop must be positive")
    # An upgrade adds compressor work to the recovered heat: dispatched output =
    # source + electricity, with electricity = output / COP. Recovered input is
    # never equal to upgraded output.
    if float(upgrade_cop) > 1.0:
        dispatched = source * float(upgrade_cop) / (float(upgrade_cop) - 1.0)
        electricity = dispatched / float(upgrade_cop)
    else:
        dispatched, electricity = source, 0.0
    delivered = dispatched * (1.0 - float(network_loss_fraction))
    buyer_avoidable = delivered * float(buyer_avoidable_cost_per_mwh_th)
    buyer_costs = (
        float(buyer_power_cost)
        + float(buyer_other_operating_cost)
        + float(annualized_network_and_equipment_cost)
    )
    ceiling = (buyer_avoidable - buyer_costs) / source
    floor = float(supplier_net_incremental_cost) / source
    surplus = max(0.0, ceiling - floor) * source
    deal: dict[str, Any] = {
        "status": "negotiable" if ceiling > floor else "no_deal",
        "delivered_mwh_th": delivered,
        "dispatched_mwh_th": dispatched,
        "lost_mwh_th": dispatched - delivered,
        "upgrade_electricity_mwh": electricity,
        "electricity_cost": electricity * float(electricity_price_per_mwh),
        "buyer_avoidable_cost": buyer_avoidable,
        "buyer_costs": buyer_costs,
        "ceiling_per_source_mwh": ceiling,
        "floor_per_source_mwh": floor,
        "price_range": [floor, ceiling] if ceiling > floor else None,
        "joint_surplus": surplus,
        "display": {
            "ceiling": price(ceiling, "source MWh_th"),
            "floor": price(floor, "source MWh_th"),
            "joint_surplus": money(surplus),
        },
    }
    if transfer_price_per_source_mwh is not None:
        transfer = float(transfer_price_per_source_mwh) * source
        deal["transfer"] = {
            "price_per_source_mwh": float(transfer_price_per_source_mwh),
            "total": transfer,
            "buyer_retained": buyer_avoidable - buyer_costs - transfer,
            "supplier_retained": transfer - float(supplier_net_incremental_cost),
        }
    return {**base, **deal}
