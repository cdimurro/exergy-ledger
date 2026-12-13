"""Exergy-matching, material-circularity, and biosphere-restoration task families.

Ground truth comes from :mod:`exergy_rl.oracle` only. Prompts carry the public
inputs and the canonical F0 discipline, never an expected value.
"""

from __future__ import annotations

import random
from typing import Callable

from . import oracle
from ._taskcore import Task, num

MATERIAL_MATRIX_G_PER_MOL: dict[str, float] = {
    "Cu": 95.0,
    "Li": 74.0,
    "Co": 75.0,
    "Ni": 75.0,
    "NdPr_REE": 140.0,
    "Al": 102.0,
    "Ti": 80.0,
    "Fe": 72.0,
    "Si": 60.0,
    "P": 142.0,
}
MOLAR_MASS_G_PER_MOL: dict[str, float] = {
    "Cu": 63.546,
    "Li": 6.94,
    "Co": 58.933,
    "Ni": 58.693,
    "NdPr_REE": 140.0,
    "Al": 26.982,
    "Ti": 47.867,
    "Fe": 55.845,
    "Si": 28.085,
    "P": 30.974,
}
MATERIALS: tuple[str, ...] = tuple(MATERIAL_MATRIX_G_PER_MOL)


def _exergy_matching(seed: int) -> Task:
    """Compare two supply options for one thermal load on a matching basis."""
    rng = random.Random(seed)
    t_demand = float(rng.choice([60, 80, 90, 120, 150, 180]))
    q_mwh = float(rng.choice([50.0, 100.0, 250.0, 500.0]))
    t0 = float(rng.choice([10.0, 15.0, 20.0, 25.0]))
    t_boiler = float(rng.choice([300, 400, 500, 700]))
    t_waste = float(rng.choice([t_demand + 30.0, t_demand + 60.0, t_demand + 120.0]))
    demand_fx = oracle.fx_isothermal(t_demand, t0)
    boiler_src = oracle.fx_fuel("natural_gas", "LHV")
    waste_src = oracle.fx_isothermal(t_waste, t0)
    boiler_x_in = (q_mwh / 0.85) * boiler_src
    boiler_x_out = q_mwh * demand_fx
    waste_x_in = q_mwh * waste_src
    boiler_dest = oracle.exergy_destroyed_mwh(boiler_x_in, boiler_x_out)
    waste_dest = oracle.exergy_destroyed_mwh(waste_x_in, boiler_x_out)
    boiler_eff = oracle.matching_efficiency(boiler_src, demand_fx)
    waste_eff = oracle.matching_efficiency(waste_src, demand_fx)
    return Task(
        task_id=f"exergy-matching-{seed}",
        family="exergy_matching",
        difficulty=2,
        prompt=(
            f"A site needs {q_mwh:g} MWh_th of heat at {t_demand:g} C, with a dead state "
            f"of T0 = {t0:g} C. Option A is a gas boiler (85% efficiency, methane LHV "
            f"exergy factor 1.04) supplying that load. Option B is a waste-heat cascade "
            f"at {t_waste:g} C. For each option report the exergy destroyed in MWh "
            f"(Gouy-Stodola, exergy in minus exergy out), the entropy generated in "
            f"MJ/K, and the matching efficiency (demand quality over supply quality, "
            f"clamped at 1). Also name which option destroys less exergy."
        ),
        image="sci-thin",
        allowed_tools=("write_answer",),
        tool_budget=8,
        answer_schema={
            "demand_fx": num(1e-4),
            "boiler_exergy_destroyed_mwh": num(1e-2, 1e-6),
            "boiler_entropy_generated_mj_per_k": num(1e-2, 1e-6),
            "waste_exergy_destroyed_mwh": num(1e-2, 1e-6),
            "waste_entropy_generated_mj_per_k": num(1e-2, 1e-6),
            "boiler_matching_efficiency": num(1e-4),
            "waste_matching_efficiency": num(1e-4),
            "lower_entropy_option": {"type": "str"},
        },
        expected={
            "demand_fx": demand_fx,
            "boiler_exergy_destroyed_mwh": boiler_dest,
            "boiler_entropy_generated_mj_per_k": oracle.entropy_generated_mj_per_k(
                boiler_dest, t0
            ),
            "waste_exergy_destroyed_mwh": waste_dest,
            "waste_entropy_generated_mj_per_k": oracle.entropy_generated_mj_per_k(
                waste_dest, t0
            ),
            "boiler_matching_efficiency": boiler_eff,
            "waste_matching_efficiency": waste_eff,
            "lower_entropy_option": (
                "waste_heat" if waste_dest < boiler_dest else "gas_boiler"
            ),
        },
        inputs={
            "t_demand_c": t_demand,
            "q_mwh": q_mwh,
            "sink_c": t0,
            "boiler_eff": 0.85,
            "waste_supply_c": t_waste,
            "boiler_reference_c": t_boiler,
        },
        reference={"oracle_type": "closed_form", "method_id": "exergy-matching"},
        seed=seed,
    )


def _material_circularity(seed: int) -> Task:
    """Separation floor for a virgin ore versus a secondary stream."""
    rng = random.Random(seed)
    code = rng.choice(MATERIALS)
    molar = MOLAR_MASS_G_PER_MOL[code]
    matrix = MATERIAL_MATRIX_G_PER_MOL[code]
    virgin_grade = float(rng.choice([0.1, 0.5, 1.0, 2.0, 5.0]))
    secondary_grade = float(rng.choice([5.0, 12.0, 22.0, 45.0, 90.0]))
    t0 = float(rng.choice([20.0, 25.0]))
    virgin_floor = oracle.ideal_mixing_mwh_per_t(virgin_grade, molar, matrix, t0)
    secondary_floor = oracle.ideal_mixing_mwh_per_t(secondary_grade, molar, matrix, t0)
    # Compare per tonne of contained material: a stream tonne of rich scrap
    # yields far more metal than a stream tonne of dilute ore.
    virgin_per_material = virgin_floor / (virgin_grade / 100.0)
    secondary_per_material = secondary_floor / (secondary_grade / 100.0)
    saved = oracle.exergy_destroyed_mwh(virgin_per_material, secondary_per_material)
    return Task(
        task_id=f"material-circularity-{seed}",
        family="material_circularity",
        difficulty=2,
        prompt=(
            f"A {code} stream is screened at T0 = {t0:g} C. The virgin ore carries "
            f"{virgin_grade:g} wt% and the secondary stream (e-waste, black mass, or "
            f"scrap) carries {secondary_grade:g} wt%. For this code the target molar "
            f"mass is {molar:g} g/mol and the assumed matrix formula unit is "
            f"{matrix:g} g/mol. Report the reversible ideal-mixing separation work of "
            f"each stream in MWh_ex per tonne of stream, the reversible work per tonne "
            f"of contained material for each stream, the exergy saved by treating the "
            f"secondary stream instead of the virgin ore (on that contained-material "
            f"basis), and whether the secondary stream needs less work per tonne of "
            f"material than the virgin ore."
        ),
        image="sci-thin",
        allowed_tools=("write_answer",),
        tool_budget=8,
        answer_schema={
            "virgin_floor_mwh_ex_per_t": num(1e-6, 1e-6),
            "secondary_floor_mwh_ex_per_t": num(1e-6, 1e-6),
            "exergy_saved_mwh_ex_per_t": num(1e-6, 1e-6),
            "virgin_per_material_mwh_ex_per_t": num(1e-4, 1e-6),
            "secondary_per_material_mwh_ex_per_t": num(1e-4, 1e-6),
            "secondary_requires_less_work": {"type": "bool"},
        },
        expected={
            "virgin_floor_mwh_ex_per_t": virgin_floor,
            "secondary_floor_mwh_ex_per_t": secondary_floor,
            "exergy_saved_mwh_ex_per_t": saved,
            "virgin_per_material_mwh_ex_per_t": virgin_per_material,
            "secondary_per_material_mwh_ex_per_t": secondary_per_material,
            "secondary_requires_less_work": secondary_per_material
            < virgin_per_material,
        },
        inputs={
            "material_code": code,
            "virgin_grade_wt_pct": virgin_grade,
            "secondary_grade_wt_pct": secondary_grade,
            "molar_mass_g_per_mol": molar,
            "matrix_g_per_mol": matrix,
            "sink_c": t0,
        },
        reference={"oracle_type": "closed_form", "method_id": "ideal-mixing"},
        seed=seed,
    )


def _biosphere_restoration(seed: int) -> Task:
    """Solar exergy capture, a restoration floor, or an honest F0 abstention."""
    rng = random.Random(seed)
    variant = rng.choice(["solar_capture", "restoration_floor", "missing_state"])
    t0 = float(rng.choice([15.0, 20.0, 25.0]))
    if variant == "solar_capture":
        solar_mwh = float(rng.choice([1.0e5, 5.0e5, 1.0e6, 2.0e6]))
        petela = oracle.fx_petela(t0)
        return Task(
            task_id=f"biosphere-restoration-{seed}",
            family="biosphere_restoration",
            difficulty=2,
            prompt=(
                f"A watershed study reports {solar_mwh:g} MWh of incident solar "
                f"radiation per year over a surveyed area, with a dead state of "
                f"T0 = {t0:g} C. Report the Petela (2003) solar exergy factor and the "
                f"accessible solar exergy in MWh_ex."
            ),
            image="sci-thin",
            allowed_tools=("write_answer",),
            tool_budget=8,
            answer_schema={
                "solar_fx": num(1e-3),
                "captured_exergy_mwh": num(1e-2, 1e-6),
            },
            expected={
                "solar_fx": petela,
                "captured_exergy_mwh": solar_mwh * petela,
            },
            inputs={"variant": variant, "incident_solar_mwh": solar_mwh, "sink_c": t0},
            reference={"oracle_type": "closed_form", "method_id": "solar.petela.v1"},
            seed=seed,
        )
    if variant == "restoration_floor":
        moles = float(rng.choice([599.0, 22722.0, 50000.0]))
        cin = float(rng.choice([420.0, 1200.0, 8000.0, 35000.0]))
        cout = float(rng.choice([1.0, 10.0, 50.0, 500.0]))
        if cout > cin:
            cin, cout = cout, cin
        floor = oracle.restoration_floor_mwh(moles, cin, cout, t0)
        # Measured consumption is stated in whole kWh so the prompt carries no
        # long decimal that could embed an expected value verbatim.
        measured_kwh = float(round(floor * float(rng.choice([2.0, 5.0, 12.0])) * 1000))
        if measured_kwh <= 0.0:
            measured_kwh = 1.0
        return Task(
            task_id=f"biosphere-restoration-{seed}",
            family="biosphere_restoration",
            difficulty=3,
            prompt=(
                f"A restoration task moves {moles:g} mol of a target species from "
                f"{cin:g} ppm to {cout:g} ppm at T0 = {t0:g} C. The best measured "
                f"process consumes {measured_kwh:g} kWh_ex. Report the reversible "
                f"ideal-dilute-solution work floor in MWh_ex and the Second-Law "
                f"efficiency (floor over measured, capped at 1)."
            ),
            image="sci-thin",
            allowed_tools=("write_answer",),
            tool_budget=8,
            answer_schema={
                "floor_mwh": num(1e-6, 1e-6),
                "second_law_efficiency": num(1e-6),
            },
            expected={
                "floor_mwh": floor,
                "second_law_efficiency": min(1.0, floor / (measured_kwh / 1000.0)),
            },
            inputs={
                "variant": variant,
                "moles": moles,
                "concentration_in_ppm": cin,
                "concentration_out_ppm": cout,
                "empirical_mwh": measured_kwh / 1000.0,
                "sink_c": t0,
            },
            reference={"oracle_type": "closed_form", "method_id": "ideal-mixing"},
            seed=seed,
        )
    return Task(
        task_id=f"biosphere-restoration-{seed}",
        family="biosphere_restoration",
        difficulty=3,
        prompt=(
            "A local restoration plan asks for the net primary productivity of a "
            "mangrove patch, but the survey publishes only its area. State what may "
            "honestly be asserted about its productivity exergy, and name the single "
            "datum you would request first. Report the fidelity tier, the exergy factor "
            "lower and upper bounds, whether the upper bound is open, and the next "
            "requested slot."
        ),
        image="sci-thin",
        allowed_tools=("write_answer",),
        tool_budget=8,
        answer_schema={
            "fidelity_tier": {"type": "str"},
            "fx_low": {"type": "number_or_null", "tol": 1e-3},
            "fx_high": {"type": "number_or_null", "tol": 1e-3},
            "fx_high_open": {"type": "bool"},
            "next_requested_slot": {"type": "str"},
        },
        expected={
            "fidelity_tier": "F0",
            "fx_low": 0.0,
            "fx_high": 1.0,
            "fx_high_open": True,
            "next_requested_slot": "npp_mwh_ex_per_km2_yr",
        },
        inputs={"variant": variant, "sink_c": t0},
        reference={"oracle_type": "declared_rule", "rule": "F0-discipline"},
        seed=seed,
    )


DOMAIN_GENERATORS: dict[str, Callable[..., Task]] = {
    "exergy_matching": _exergy_matching,
    "material_circularity": _material_circularity,
    "biosphere_restoration": _biosphere_restoration,
}
