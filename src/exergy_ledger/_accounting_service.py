"""Case A: pricing one job from a purchased carrier to service units."""

from __future__ import annotations

from typing import Any

from ._accounting_core import (
    MONTHS_PER_YEAR,
    SCOPES,
    capacity,
    crf,
    evidence_label,
    price,
    withheld,
)
from .units_adapter import convert_energy_unit


def break_even_input_price(
    price_per_mwh_useful: float, *, input_unit: str, delivered_efficiency: float
) -> float:
    """Input price at which another route matches price_per_mwh_useful."""

    if delivered_efficiency <= 0:
        raise ValueError("delivered_efficiency must be positive")
    conversion = convert_energy_unit(1.0, input_unit)
    if not conversion["ok"]:
        raise ValueError(conversion["reason"])
    return (
        float(price_per_mwh_useful)
        * conversion["mwh_per_unit"]
        * float(delivered_efficiency)
    )


def _annual(
    *,
    scope: str,
    useful_mwh: float | None,
    service_quantity: float | None,
    mwh_per_unit: float,
    efficiency: float | None,
    price_in: float,
    new_billing_peak_kw: float,
    demand_charge_per_kw_month: float,
    other_annual_operating_cost: float,
    capital_cost: float,
    discount_rate: float,
    years: int,
    annual_operating_hours: float | None,
) -> dict[str, Any]:
    if useful_mwh is None and service_quantity is not None and efficiency:
        useful_mwh = float(service_quantity) * mwh_per_unit * float(efficiency)
    if useful_mwh is None:
        return {"status": "unavailable", "reason": "Missing annual useful energy"}
    input_mwh = float(useful_mwh) / float(efficiency) if efficiency else None
    energy_charge = None if input_mwh is None else input_mwh * price_in
    demand = (
        float(new_billing_peak_kw) * float(demand_charge_per_kw_month) * MONTHS_PER_YEAR
    )
    operating = (
        None
        if energy_charge is None
        else energy_charge + demand + float(other_annual_operating_cost)
    )
    annualized_capital = (
        float(capital_cost) * crf(discount_rate, years) if years else 0.0
    )
    lifetime = None if operating is None else operating + annualized_capital
    return {
        "status": "available",
        "useful_mwh": float(useful_mwh),
        "input_mwh": input_mwh,
        "energy_charges": energy_charge,
        "demand_charges": demand,
        "operating_cost": operating,
        "lifetime_cost": lifetime,
        "annualized_capital": annualized_capital,
        "selected_scope_value": {
            "energy_charges_only": energy_charge,
            "operating_cost": operating,
            "lifetime_cost": lifetime,
        }[scope],
        "peak_from_annual_kw": (
            None
            if not annual_operating_hours or not efficiency
            else float(useful_mwh)
            / float(efficiency)
            / float(annual_operating_hours)
            * 1000.0
        ),
    }


def compute_fuel_to_service_cost(
    *,
    input_price: float,
    input_unit: str = "MMBtu_IT",
    price_basis: str | None = "HHV",
    target_basis: str | None = None,
    hhv_to_lhv_ratio: float | None = None,
    delivered_efficiency: float | None = None,
    cop: float | None = None,
    scope: str = "energy_charges_only",
    evidence: str = "observed_transaction",
    rate_status: str = "current",
    annual_useful_mwh: float | None = None,
    service_quantity: float | None = None,
    service_unit: str = "1000 L",
    service_allocation_rule: str | None = None,
    annual_operating_hours: float | None = None,
    required_peak_kw: float | None = None,
    offered_capacity_kw: float | None = None,
    confirmed_backup_kw: float = 0.0,
    new_billing_peak_kw: float = 0.0,
    demand_charge_per_kw_month: float = 0.0,
    other_annual_operating_cost: float = 0.0,
    capital_cost: float = 0.0,
    discount_rate: float = 0.0,
    years: int = 0,
    currency: str = "USD",
) -> dict[str, Any]:
    """Price one job from a purchased carrier through to service units."""

    if scope not in SCOPES:
        raise ValueError(f"unknown scope {scope!r}; expected one of {list(SCOPES)}")
    label = evidence_label(evidence)
    if rate_status != "current":
        return {
            "ok": False,
            "status": "stale_rate",
            "currency": currency,
            "reason": "An expired rate cannot generate a current quote",
            "missing_field": "current_rate",
        }
    conversion = convert_energy_unit(
        1.0,
        input_unit,
        price_basis=price_basis,
        target_basis=target_basis,
        hhv_to_lhv_ratio=hhv_to_lhv_ratio,
    )
    if not conversion["ok"]:
        return {**conversion, "currency": currency}
    mwh_per_unit = float(conversion["value"])
    efficiency = cop if cop is not None else delivered_efficiency
    price_in = float(input_price) / mwh_per_unit
    buy = {
        "status": "available",
        "value_per_mwh_in": price_in,
        "unit": "MWh_in",
        "display": price(price_in, "MWh_in"),
        "as_billed": {"price": float(input_price), "unit": input_unit},
        "energy_basis": conversion["energy_basis"],
    }
    if efficiency is None:
        reaches: dict[str, Any] = withheld(
            "Missing conversion efficiency/COP", "delivered_efficiency"
        )
    elif float(efficiency) <= 0:
        return {
            "ok": False,
            "status": "invalid_evidence",
            "currency": currency,
            "reason": "Delivered efficiency or COP must be positive",
            "missing_field": "delivered_efficiency",
        }
    else:
        useful = price_in / float(efficiency)
        reaches = {
            "status": "available",
            "value_per_mwh_useful": useful,
            "unit": "MWh_useful",
            "display": price(useful, "MWh_th"),
            "delivered_efficiency": float(efficiency),
        }
    annual = _annual(
        scope=scope,
        useful_mwh=annual_useful_mwh,
        service_quantity=service_quantity,
        mwh_per_unit=mwh_per_unit,
        efficiency=efficiency,
        price_in=price_in,
        new_billing_peak_kw=new_billing_peak_kw,
        demand_charge_per_kw_month=demand_charge_per_kw_month,
        other_annual_operating_cost=other_annual_operating_cost,
        capital_cost=capital_cost,
        discount_rate=discount_rate,
        years=years,
        annual_operating_hours=annual_operating_hours,
    )
    if service_quantity is not None and service_allocation_rule:
        attributed = annual.get("selected_scope_value")
        per_unit = None if attributed is None else attributed / float(service_quantity)
        job: dict[str, Any] = {
            "status": "available",
            "value_per_service_unit": per_unit,
            "unit": service_unit,
            "display": None if per_unit is None else price(per_unit, service_unit),
            "service_quantity": float(service_quantity),
            "allocation_rule": service_allocation_rule,
        }
    else:
        job = withheld(
            "Missing service quantity or allocation rule",
            "service_quantity"
            if service_quantity is None
            else "service_allocation_rule",
        )
    return {
        "ok": True,
        "status": "priced",
        "scope": scope,
        "evidence": evidence,
        "evidence_label": label,
        "implies_observed_trade": evidence == "observed_transaction",
        "currency": currency,
        "input": {
            "price": float(input_price),
            "unit": input_unit,
            "mwh_per_unit": mwh_per_unit,
            "price_per_mwh_in": price_in,
            "energy_basis": conversion["energy_basis"],
        },
        "displays": {
            "what_i_buy": buy,
            "what_reaches_the_job": reaches,
            "what_the_job_costs": job,
        },
        "annual": annual,
        "capacity": capacity(
            required_peak_kw, offered_capacity_kw, confirmed_backup_kw
        ),
    }
