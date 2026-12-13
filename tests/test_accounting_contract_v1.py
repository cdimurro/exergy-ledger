"""Accounting contract v1 arithmetic for Cases A, B and C."""

from __future__ import annotations

import pytest

from exergy_ledger.accounting import (
    break_even_input_price,
    compare_service_compatibility,
    compute_fuel_to_service_cost,
    evaluate_replacement_decision,
    evaluate_stranded_heat_pricing,
)
from exergy_ledger.units_adapter import MWH_PER_BTU_IT


def test_case_a_gas_resistance_and_heat_pump():
    gas = compute_fuel_to_service_cost(
        input_price=12.0,
        input_unit="MMBtu_IT",
        price_basis="HHV",
        delivered_efficiency=0.80,
        annual_useful_mwh=4000.0,
        service_quantity=100_000.0,
        service_allocation_rule="allocated wash-water load",
    )
    assert gas["displays"]["what_i_buy"]["value_per_mwh_in"] == pytest.approx(
        40.9457, abs=1e-3
    )
    assert gas["displays"]["what_reaches_the_job"][
        "value_per_mwh_useful"
    ] == pytest.approx(51.1821, abs=1e-3)
    assert gas["displays"]["what_the_job_costs"][
        "value_per_service_unit"
    ] == pytest.approx(2.04728, abs=1e-4)
    assert gas["annual"]["energy_charges"] == pytest.approx(204_728, abs=1)
    assert gas["evidence_label"] == "Observed transaction"

    resistance = compute_fuel_to_service_cost(
        input_price=0.105,
        input_unit="kWh",
        delivered_efficiency=1.0,
        annual_useful_mwh=4000.0,
        service_quantity=100_000.0,
        service_allocation_rule="allocated wash-water load",
    )
    assert resistance["displays"]["what_i_buy"]["value_per_mwh_in"] == pytest.approx(
        105.0
    )
    assert resistance["displays"]["what_the_job_costs"][
        "value_per_service_unit"
    ] == pytest.approx(4.2)
    assert resistance["annual"]["energy_charges"] == pytest.approx(420_000)

    pump = compute_fuel_to_service_cost(
        input_price=0.105,
        input_unit="kWh",
        cop=3.0,
        annual_useful_mwh=4000.0,
        service_quantity=100_000.0,
        service_allocation_rule="allocated wash-water load",
    )
    assert pump["displays"]["what_reaches_the_job"][
        "value_per_mwh_useful"
    ] == pytest.approx(35.0)
    assert pump["displays"]["what_the_job_costs"][
        "value_per_service_unit"
    ] == pytest.approx(1.4)
    assert pump["annual"]["energy_charges"] == pytest.approx(140_000)
    assert gas["annual"]["energy_charges"] - pump["annual"][
        "energy_charges"
    ] == pytest.approx(64_728, abs=1)


def test_case_a_break_even_and_new_peak():
    gas_useful = 12.0 / (1_000_000.0 * MWH_PER_BTU_IT) / 0.80
    assert break_even_input_price(
        gas_useful, input_unit="kWh", delivered_efficiency=3.0
    ) == pytest.approx(0.153546, abs=1e-6)
    pump = compute_fuel_to_service_cost(
        input_price=0.105,
        input_unit="kWh",
        cop=3.0,
        annual_useful_mwh=4000.0,
        new_billing_peak_kw=400,
        demand_charge_per_kw_month=15.0,
    )
    assert pump["annual"]["demand_charges"] == pytest.approx(72_000)
    assert pump["annual"]["operating_cost"] - 204_728.4979876765 == pytest.approx(
        7_272, abs=1
    )


def test_case_a_withholds_missing_evidence():
    no_efficiency = compute_fuel_to_service_cost(
        input_price=12.0, input_unit="MMBtu_IT"
    )
    assert no_efficiency["displays"]["what_i_buy"]["value_per_mwh_in"] == pytest.approx(
        40.9457, abs=1e-3
    )
    reaches = no_efficiency["displays"]["what_reaches_the_job"]
    assert reaches["status"] == "withheld"
    assert reaches["reason"] == "Missing conversion efficiency/COP"

    no_rule = compute_fuel_to_service_cost(
        input_price=0.105,
        input_unit="kWh",
        delivered_efficiency=1.0,
        annual_useful_mwh=4000.0,
        service_quantity=100_000.0,
    )
    assert (
        no_rule["displays"]["what_the_job_costs"]["missing_field"]
        == "service_allocation_rule"
    )

    stale = compute_fuel_to_service_cost(
        input_price=0.30, input_unit="kWh", rate_status="expired"
    )
    assert stale["ok"] is False and stale["status"] == "stale_rate"

    with pytest.raises(ValueError):
        compute_fuel_to_service_cost(input_price=1.0, scope="vibes")
    with pytest.raises(ValueError):
        compute_fuel_to_service_cost(input_price=1.0, evidence="made_up")


def test_case_a_capacity_test():
    short = compute_fuel_to_service_cost(
        input_price=12.0,
        input_unit="MMBtu_IT",
        delivered_efficiency=0.8,
        required_peak_kw=1000,
        offered_capacity_kw=900,
    )
    assert short["capacity"]["feasible"] is False
    covered = compute_fuel_to_service_cost(
        input_price=12.0,
        input_unit="MMBtu_IT",
        delivered_efficiency=0.8,
        required_peak_kw=1000,
        offered_capacity_kw=900,
        confirmed_backup_kw=100,
    )
    assert covered["capacity"]["feasible"] is True


def test_case_b_exact_numbers():
    result = evaluate_replacement_decision(
        baseline_cost=1_200_000, option_cost=1_650_000, annual_savings=150_000
    )
    case = result["case"]
    assert case["incremental_outlay"] == pytest.approx(450_000)
    assert case["simple_payback_years"] == pytest.approx(3.0)
    assert case["npv"] == pytest.approx(148_907, abs=1)
    assert case["max_bid_at_zero_npv"] == pytest.approx(1_798_907, abs=1)
    assert case["break_even_annual_savings"] == pytest.approx(112_705, abs=1)
    assert result["recommend"] is True
    assert result["implies_observed_trade"] is False


def test_case_b_negative_cases():
    zero = evaluate_replacement_decision(
        baseline_cost=1_200_000, option_cost=1_650_000, annual_savings=0.0
    )
    assert zero["case"]["npv"] == pytest.approx(-450_000)
    assert zero["case"]["simple_payback_years"] is None
    assert zero["recommend"] is False
    low = evaluate_replacement_decision(
        baseline_cost=1_200_000, option_cost=1_650_000, annual_savings=100_000
    )
    assert low["case"]["npv"] < 0
    conditional = evaluate_replacement_decision(
        baseline_cost=1_200_000,
        option_cost=1_650_000,
        annual_savings=150_000,
        baseline_due_now=None,
    )
    assert conditional["status"] == "conditional"
    assert conditional["standalone"]["npv"] == pytest.approx(148_907, abs=1)
    assert conditional["deferred"]["npv"] != conditional["standalone"]["npv"]
    infeasible = evaluate_replacement_decision(
        baseline_cost=1_200_000,
        option_cost=1_650_000,
        annual_savings=150_000,
        required_peak_kw=1000,
        offered_capacity_kw=900,
    )
    assert infeasible["status"] == "infeasible"
    assert infeasible["recommend"] is False


def _case_c(**overrides):
    data = dict(
        coincident_extraction_mwh=600,
        upgrade_cop=3.0,
        electricity_price_per_mwh=100.0,
        network_loss_fraction=0.10,
        buyer_avoidable_cost_per_mwh_th=60.0,
        buyer_power_cost=30_000,
        buyer_other_operating_cost=3_000,
        annualized_network_and_equipment_cost=6_000,
        supplier_net_incremental_cost=2_400,
        transfer_price_per_source_mwh=10.0,
    )
    data.update(overrides)
    return evaluate_stranded_heat_pricing(**data)


def test_case_c_exact_numbers():
    result = _case_c()
    assert result["delivered_mwh_th"] == pytest.approx(810)
    assert result["dispatched_mwh_th"] == pytest.approx(900)
    assert result["lost_mwh_th"] == pytest.approx(90)
    assert result["buyer_avoidable_cost"] == pytest.approx(48_600)
    assert result["buyer_costs"] == pytest.approx(39_000)
    assert result["ceiling_per_source_mwh"] == pytest.approx(16.0)
    assert result["floor_per_source_mwh"] == pytest.approx(4.0)
    assert result["joint_surplus"] == pytest.approx(7_200)
    assert result["transfer"]["buyer_retained"] == pytest.approx(3_600)
    assert result["transfer"]["supplier_retained"] == pytest.approx(3_600)
    assert result["is_observed_trade"] is False
    assert result["implies_observed_trade"] is False
    assert result["evidence_label"] == "Negotiated range"


def test_case_c_negative_cases():
    low = _case_c(buyer_avoidable_cost_per_mwh_th=50.0)
    assert low["status"] == "no_deal"
    assert low["ceiling_per_source_mwh"] == pytest.approx(2.5)
    assert low["price_range"] is None
    route = _case_c(route_cost_known=False)
    assert route["status"] == "conditional_threshold"
    zero = _case_c(coincident_extraction_mwh=0.0)
    assert zero["status"] == "no_identified_use"
    assert zero["price_range"] is None
    with pytest.raises(ValueError):
        _case_c(upgrade_cop=0.0)


def test_val_12_service_compatibility():
    mismatch = compare_service_compatibility(
        {
            "service": "brewery_wash_water",
            "quality": "65 C",
            "delivery": "tank inlet",
            "cost_per_unit": 50.0,
        },
        {
            "service": "cold_storage_refrigeration",
            "quality": "-20 C",
            "delivery": "cold room",
            "cost_per_unit": 30.0,
        },
    )
    assert mismatch["comparable"] is False
    assert "not the same job" in mismatch["reason"]
    same = compare_service_compatibility(
        {"service": "wash_water", "quality": "65 C", "delivery": "inlet"},
        {"service": "Wash_Water", "quality": "65 C", "delivery": "inlet"},
    )
    assert same["comparable"] is True


def test_val_12_2_household_heater_energy_charge():
    first = compute_fuel_to_service_cost(
        input_price=0.20,
        input_unit="kWh",
        delivered_efficiency=1.0,
        annual_useful_mwh=0.010,
        service_quantity=10.0,
        service_unit="kWh_th",
        service_allocation_rule="metered heater output",
    )
    assert first["annual"]["energy_charges"] == pytest.approx(2.0)
    second = compute_fuel_to_service_cost(
        input_price=0.30,
        input_unit="kWh",
        delivered_efficiency=1.0,
        annual_useful_mwh=0.010,
        service_quantity=10.0,
        service_unit="kWh_th",
        service_allocation_rule="metered heater output",
    )
    assert second["annual"]["energy_charges"] == pytest.approx(3.0)
