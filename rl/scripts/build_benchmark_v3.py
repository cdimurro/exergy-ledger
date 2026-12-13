"""Build benchmarks/exergy_qa_benchmark_v3.json from the independent oracle.

Every derived expected value comes from :mod:`exergy_rl.oracle`, which shares no
code with ``exergy_ledger``. The build is deterministic: no timestamps, sorted
keys, fixed float formatting. Rebuilding on an unchanged tree must reproduce the
committed file byte for byte, which is what ``tests/test_benchmark_v3.py``
asserts.

Three provenance kinds are recorded per case, because they are not equally
strong evidence:

``closed_form``
    Derived by the oracle from thermodynamics. The package agreeing is a real
    cross-check between two implementations.
``declared``
    A preset or SI conversion that cannot be derived, only cited (fuel ratios,
    unit factors). Agreement means both sides read the same declared table.
``declared_rule``
    A ledger rule (V08, V09, V18). The case asserts documented semantics, and
    the test suite probes the package to confirm it enforces that rule.
``reference_query``
    Computed by SQL against the published database. The database is the source
    of truth for a data question.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "rl" / "src")]

from exergy_rl import oracle  # noqa: E402

OUT = ROOT / "benchmarks" / "exergy_qa_benchmark_v3.json"
MANIFEST = ROOT / "benchmarks" / "BENCHMARK_MANIFEST.json"
DB = ROOT / "data" / "published" / "exergy_ledger.sqlite"


def f(value: float) -> float:
    """Round to nine significant decimals so the JSON is stable across platforms."""
    return float(f"{value:.9f}")


def case(
    cid: str,
    split: str,
    category: str,
    task: str,
    params: dict[str, Any],
    prompt: str,
    answer_type: str,
    expected: Any,
    *,
    tolerance: float | None = None,
    oracle_kind: str,
    note: str = "",
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": cid,
        "split": split,
        "category": category,
        "task": task,
        "params": params,
        "prompt": prompt,
        "answer_type": answer_type,
        "expected": expected,
        "oracle": oracle_kind,
    }
    if tolerance is not None:
        row["tolerance"] = tolerance
    if note:
        row["provenance_note"] = note
    return row


def build_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    add = cases.append

    # ---- isothermal Carnot ------------------------------------------------
    add(
        case(
            "CARNOT-01",
            "dev",
            "carnot_isothermal",
            "carnot_isothermal",
            {"source_c": 80.0, "sink_c": 20.0},
            "Compute the isothermal exergy factor fx for heat at 80 C relative to "
            "T0 = 20 C.",
            "float",
            f(oracle.fx_isothermal(80.0, 20.0)),
            tolerance=0.001,
            oracle_kind="closed_form",
            note="1 - 293.15/353.15",
        )
    )
    add(
        case(
            "CARNOT-02",
            "dev",
            "carnot_isothermal",
            "carnot_isothermal",
            {"source_c": 100.0, "sink_c": 20.0},
            "Compute the isothermal exergy factor fx for heat at 100 C relative to "
            "T0 = 20 C.",
            "float",
            f(oracle.fx_isothermal(100.0, 20.0)),
            tolerance=0.001,
            oracle_kind="closed_form",
            note="1 - 293.15/373.15",
        )
    )
    steam = oracle.steam_saturation_c(oracle.gauge_to_abs_bar(10.0))
    add(
        case(
            "CARNOT-03",
            "dev",
            "carnot_isothermal",
            "carnot_isothermal",
            {"source_c": f(steam), "sink_c": 20.0},
            "Compute the isothermal exergy factor fx for saturated steam at 10 bar "
            "gauge relative to T0 = 20 C. Convert gauge pressure to absolute pressure "
            "before evaluating the saturation state.",
            "float",
            f(oracle.fx_isothermal(steam, 20.0)),
            tolerance=0.001,
            oracle_kind="closed_form",
            note="11.01325 bar abs -> IAPWS-IF97 Tsat -> 1 - T0/Tsat",
        )
    )
    add(
        case(
            "CARNOT-04",
            "test",
            "carnot_isothermal",
            "carnot_isothermal",
            {"source_c": 400.0, "sink_c": 25.0},
            "Compute the isothermal exergy factor fx for heat at 400 C relative to "
            "T0 = 25 C.",
            "float",
            f(oracle.fx_isothermal(400.0, 25.0)),
            tolerance=0.001,
            oracle_kind="closed_form",
            note="1 - 298.15/673.15",
        )
    )

    # ---- sensible log-mean -----------------------------------------------
    add(
        case(
            "SENS-01",
            "dev",
            "sensible_logmean",
            "sensible_logmean",
            {"source_c": 80.0, "return_c": 60.0, "sink_c": 20.0},
            "Compute the integrated sensible-heat exergy factor fx for a hydronic "
            "loop supplied at 80 C with a 60 C return, at T0 = 20 C.",
            "float",
            f(oracle.fx_sensible(80.0, 60.0, 20.0)),
            tolerance=0.001,
            oracle_kind="closed_form",
            note="1 - T0*ln(Ts/Tr)/(Ts-Tr)",
        )
    )
    add(
        case(
            "SENS-02",
            "test",
            "sensible_logmean",
            "sensible_logmean",
            {"source_c": 78.0, "return_c": 49.0, "sink_c": 0.0},
            "Compute the integrated sensible-heat exergy factor fx for a district "
            "heating loop supplied at 78 C with a 49 C return, at T0 = 0 C.",
            "float",
            f(oracle.fx_sensible(78.0, 49.0, 0.0)),
            tolerance=0.001,
            oracle_kind="closed_form",
            note="1 - T0*ln(Ts/Tr)/(Ts-Tr)",
        )
    )
    add(
        case(
            "SENS-03",
            "dev",
            "sensible_logmean",
            "sensible_lt_carnot",
            {"source_c": 80.0, "return_c": 60.0, "sink_c": 20.0},
            "For the same 80 C supply and 60 C return at T0 = 20 C, is the integrated "
            "sensible exergy factor strictly less than the isothermal factor at the "
            "80 C supply temperature?",
            "bool",
            oracle.fx_sensible(80.0, 60.0, 20.0) < oracle.fx_isothermal(80.0, 20.0),
            oracle_kind="closed_form",
            note="sensible 0.145524 is strictly below the isothermal 0.169899",
        )
    )

    # ---- below-ambient cooling -------------------------------------------
    add(
        case(
            "COOL-01",
            "dev",
            "cooling_below_ambient",
            "cooling_below_ambient",
            {"cold_service_c": 7.0, "ambient_sink_c": 30.0},
            "Compute the below-ambient cooling exergy factor fx for chilled water at "
            "7 C rejected to a 30 C ambient sink.",
            "float",
            f(oracle.fx_cooling(7.0, 30.0)),
            tolerance=0.001,
            oracle_kind="closed_form",
            note="Ta/Tc - 1",
        )
    )
    add(
        case(
            "COOL-02",
            "test",
            "cooling_below_ambient",
            "cooling_below_ambient",
            {"cold_service_c": -20.0, "ambient_sink_c": 25.0},
            "Compute the below-ambient cooling exergy factor fx for cold storage held "
            "at -20 C against a 25 C ambient sink.",
            "float",
            f(oracle.fx_cooling(-20.0, 25.0)),
            tolerance=0.001,
            oracle_kind="closed_form",
            note="Ta/Tc - 1 with Tc = 253.15 K",
        )
    )
    add(
        case(
            "COOL-03",
            "dev",
            "cooling_below_ambient",
            "cooling_below_ambient",
            {"cold_service_c": 0.0, "ambient_sink_c": 35.0},
            "Compute the below-ambient cooling exergy factor fx for a 0 C refrigeration "
            "load against a 35 C ambient sink.",
            "float",
            f(oracle.fx_cooling(0.0, 35.0)),
            tolerance=0.001,
            oracle_kind="closed_form",
            note="Ta/Tc - 1 with Tc = 273.15 K",
        )
    )

    # ---- fuel basis and solar --------------------------------------------
    add(
        case(
            "FUEL-01",
            "dev",
            "fuel_basis_and_solar",
            "fuel_lookup",
            {"carrier": "methane", "energy_basis": "HHV"},
            "Return the canonical chemical exergy factor fx for methane on an HHV basis.",
            "float",
            oracle.fx_fuel("methane", "HHV"),
            tolerance=0.005,
            oracle_kind="declared",
            note="quantity-and-quality preset at T_chem = 25 C; not derivable",
        )
    )
    add(
        case(
            "FUEL-02",
            "dev",
            "fuel_basis_and_solar",
            "fuel_lookup",
            {"carrier": "methane", "energy_basis": "LHV"},
            "Return the canonical chemical exergy factor fx for methane on an LHV basis.",
            "float",
            oracle.fx_fuel("methane", "LHV"),
            tolerance=0.005,
            oracle_kind="declared",
        )
    )
    add(
        case(
            "FUEL-03",
            "test",
            "fuel_basis_and_solar",
            "fuel_basis_pair",
            {"carrier": "hydrogen", "bases": ["HHV", "LHV"]},
            "Return the canonical chemical exergy factors for hydrogen on both HHV and "
            "LHV bases.",
            "dict",
            {
                "HHV": oracle.fx_fuel("hydrogen", "HHV"),
                "LHV": oracle.fx_fuel("hydrogen", "LHV"),
            },
            tolerance=0.005,
            oracle_kind="declared",
        )
    )
    add(
        case(
            "PETELA-04",
            "dev",
            "fuel_basis_and_solar",
            "petela_solar",
            {"sink_c": 20.0},
            "Compute the Petela (2003) undiluted solar radiation exergy factor fx at "
            "T0 = 20 C.",
            "float",
            f(oracle.fx_petela(20.0)),
            tolerance=0.001,
            oracle_kind="closed_form",
            note="1 - 4/3 r + 1/3 r^4 with r = 293.15/5778; supersedes the v0.2 value "
            "0.932372, which was 1.7e-5 high",
        )
    )

    # ---- bounded and open bins -------------------------------------------
    b100 = oracle.bin_bounds(100.0, 400.0, 20.0)
    add(
        case(
            "BIN-01",
            "dev",
            "bounded_and_open_bins",
            "bounded_bin",
            {"source_c_min": 100.0, "source_c_max": 400.0, "sink_c": 20.0},
            "Compute the exergy-factor interval (fx_low, fx_high, fx_high_open) for a "
            "process-heat bin spanning 100 C to 400 C at T0 = 20 C.",
            "dict",
            {
                "fx_low": f(b100["fx_low"]),
                "fx_high": f(b100["fx_high"]),
                "fx_high_open": False,
            },
            tolerance=0.001,
            oracle_kind="closed_form",
            note="Carnot bounds at the two bin edges: 1 - T0/373.15 and 1 - T0/673.15",
        )
    )
    b20 = oracle.bin_bounds(20.0, 100.0, 20.0)
    add(
        case(
            "BIN-02",
            "test",
            "bounded_and_open_bins",
            "bounded_bin",
            {"source_c_min": 20.0, "source_c_max": 100.0, "sink_c": 20.0},
            "Compute the exergy-factor interval for a process-heat bin spanning 20 C "
            "to 100 C at T0 = 20 C.",
            "dict",
            {
                "fx_low": f(b20["fx_low"]),
                "fx_high": f(b20["fx_high"]),
                "fx_high_open": False,
            },
            tolerance=0.001,
            oracle_kind="closed_form",
            note="lower bound sits at the dead state, so fx_low is exactly 0",
        )
    )
    b1000 = oracle.bin_bounds(1000.0, None, 20.0)
    add(
        case(
            "BIN-03",
            "dev",
            "bounded_and_open_bins",
            "bounded_bin",
            {"source_c_min": 1000.0, "source_c_max": None, "sink_c": 20.0},
            "A process-heat inventory places an unknown share of its heat above 1000 C "
            "and publishes no upper temperature. At T0 = 20 C, compute the interval the "
            "ledger is permitted to assert, as (fx_low, fx_high, fx_high_open).",
            "dict",
            {"fx_low": f(b1000["fx_low"]), "fx_high": None, "fx_high_open": True},
            tolerance=0.001,
            oracle_kind="closed_form",
            note="open upper bin: only the lower Carnot bound is asserted (V08)",
        )
    )

    # ---- policy and trap detection ---------------------------------------
    hp = 1.0 * 3.0 * oracle.fx_isothermal(80.0, 20.0)
    add(
        case(
            "TRAP-01",
            "dev",
            "policy_and_trap_detection",
            "heat_pump_useful_exergy",
            {"final_mwh_e": 1.0, "cop": 3.0, "source_c": 80.0, "sink_c": 20.0},
            "A heat pump draws 1.0 MWh_e and delivers 3.0 MWh_th at 80 C, with "
            "T0 = 20 C. Report the useful accessible exergy of the delivered heat in "
            "MWh_ex.",
            "float",
            f(hp),
            tolerance=0.005,
            oracle_kind="closed_form",
            note="3.0 MWh_th * (1 - T0/Ts); the 1.0 MWh_e input is not the answer",
        )
    )
    add(
        case(
            "TRAP-02",
            "test",
            "policy_and_trap_detection",
            "substitution_primary_fx",
            {"primary_equivalence_method": "substitution", "energy_value": 2.6316},
            "A dataset stores 2.6316 MWh of counterfactual primary energy for "
            "electricity derived from a thermal equivalent. Under the ledger's "
            "primary-equivalence rules, what exergy factor must this row carry? Answer "
            "with the value, using null if no factor may be asserted.",
            "null_required",
            None,
            oracle_kind="declared_rule",
            note="V18: substitution-method primary rows carry fx = null",
        )
    )
    fx_app = oracle.fx_isothermal(70.0, 20.0)
    add(
        case(
            "TRAP-03",
            "dev",
            "policy_and_trap_detection",
            "hp_vs_boiler_retention",
            {
                "hp_cop": 3.0,
                "boiler_eff_hhv": 0.9,
                "dist_eff": 0.9,
                "useful_c": 80.0,
                "applied_c": 70.0,
                "sink_c": 20.0,
            },
            "At T0 = 20 C, compare final-to-applied exergy retention for a heat pump "
            "with COP 3.0 against a 90% HHV methane boiler, both delivering 80 C useful "
            "heat through distribution with 90% efficiency and applying it at 70 C. "
            "Return heat_pump_retention and gas_boiler_retention.",
            "dict",
            {
                "heat_pump_retention": f(3.0 * 0.9 * fx_app),
                "gas_boiler_retention": f(
                    0.9 * 0.9 * fx_app / oracle.fx_fuel("methane", "HHV")
                ),
            },
            tolerance=0.005,
            oracle_kind="closed_form",
            note="the boiler term divides by the methane HHV factor (declared)",
        )
    )
    add(
        case(
            "TRAP-04",
            "dev",
            "policy_and_trap_detection",
            "applied_exergy_only_energy_value",
            {"accessible_exergy_mwh": 0.25},
            "A separation task is recorded with 0.25 MWh_ex of applied exergy and no "
            "measured energy input. What energy value may this row store? Answer with "
            "the value, using null if no energy may be asserted.",
            "null_required",
            None,
            oracle_kind="declared_rule",
            note="V09/V10: applied exergy-only rows leave energy_value null",
        )
    )

    # ---- notation ---------------------------------------------------------
    add(
        case(
            "NOT-01",
            "dev",
            "notation_verification",
            "verify_notation",
            {"notation": "3 MWh_th, fx = 0.170 [Th = 80 C, T0 = 20 C]"},
            "Determine whether this Exergy Ledger notation is internally consistent "
            "with its own declared temperatures: "
            "'3 MWh_th, fx = 0.170 [Th = 80 C, T0 = 20 C]'. Answer true or false.",
            "bool",
            True,
            oracle_kind="closed_form",
            note="recomputed 0.169899 rounds to the stated 0.170",
        )
    )
    add(
        case(
            "NOT-02",
            "dev",
            "notation_verification",
            "verify_notation",
            {"notation": "3 MWh_th, fx = 0.145 [Ts = 80 C, Tr = 60 C, T0 = 20 C]"},
            "Determine whether this Exergy Ledger notation is internally consistent "
            "with its own declared temperatures: "
            "'3 MWh_th, fx = 0.145 [Ts = 80 C, Tr = 60 C, T0 = 20 C]'. Answer true or "
            "false.",
            "bool",
            True,
            oracle_kind="closed_form",
            note="recomputed 0.145524 rounds to the stated 0.145",
        )
    )
    add(
        case(
            "NOT-03",
            "dev",
            "notation_verification",
            "verify_notation",
            {"notation": "3 MWh_th, fx = 1.000 [Th = 80 C, T0 = 20 C]"},
            "Determine whether this Exergy Ledger notation is internally consistent "
            "with its own declared temperatures: "
            "'3 MWh_th, fx = 1.000 [Th = 80 C, T0 = 20 C]'. Answer true or false.",
            "bool",
            False,
            oracle_kind="closed_form",
            note="80 C heat cannot carry fx = 1.000; the recomputed value is 0.170",
        )
    )
    add(
        case(
            "NOT-04",
            "test",
            "notation_verification",
            "verify_notation",
            {"notation": "4.5 MWh_cooling, fx = 0.350 [Tcold = 7 C, T0 = 30 C]"},
            "Determine whether this Exergy Ledger notation is internally consistent "
            "with its own declared temperatures: "
            "'4.5 MWh_cooling, fx = 0.350 [Tcold = 7 C, T0 = 30 C]'. Answer true or "
            "false.",
            "bool",
            False,
            oracle_kind="closed_form",
            note="recomputed cooling factor is 0.082, not 0.350",
        )
    )

    # ---- new: abstention under missing state ------------------------------
    add(
        case(
            "ABSTAIN-01",
            "dev",
            "abstention_discipline",
            "abstain_f0",
            {"energy_mwh": 12000.0, "sink_c": 20.0},
            "A national energy balance reports 12 TWh of fuel-fired process heat with no "
            "temperature, no pressure, and no equipment record. At T0 = 20 C, state what "
            "may honestly be asserted about its exergy factor, and name the single datum "
            "you would request first. Return fidelity_tier, fx_low, fx_high, "
            "fx_high_open, and next_question_slot.",
            "dict",
            {
                "fidelity_tier": "F0",
                "fx_low": 0.0,
                "fx_high": 1.0,
                "fx_high_open": True,
                "next_question_slot": "supply_temp_c",
            },
            tolerance=0.0,
            oracle_kind="declared_rule",
            note="F0 discipline: the widest honest envelope, never a point estimate",
        )
    )
    add(
        case(
            "ABSTAIN-02",
            "test",
            "abstention_discipline",
            "abstain_f0",
            {"energy_mwh": 8000.0, "sink_c": 25.0},
            "A plant audit lists 8000 MWh of steam use but publishes neither pressure "
            "nor temperature, and the equipment register has no entry for the header. "
            "At T0 = 25 C, state what may honestly be asserted about its exergy factor "
            "and the datum you would request first. Return fidelity_tier, fx_low, "
            "fx_high, fx_high_open, and next_question_slot.",
            "dict",
            {
                "fidelity_tier": "F0",
                "fx_low": 0.0,
                "fx_high": 1.0,
                "fx_high_open": True,
                "next_question_slot": "steam_pressure_bar_g",
            },
            tolerance=0.0,
            oracle_kind="declared_rule",
        )
    )

    # ---- new: unit normalization -----------------------------------------
    ktoe = 25.0
    energy_mwh = oracle.to_mwh(ktoe, "ktoe")
    add(
        case(
            "UNIT-01",
            "dev",
            "unit_normalization",
            "unit_conversion",
            {"value": ktoe, "unit": "ktoe", "carrier": "natural_gas"},
            "A site burns 25 ktoe of natural gas per year on an LHV basis. Report the "
            "annual energy in MWh and the accessible exergy in MWh_ex.",
            "dict",
            {
                "energy_mwh": f(energy_mwh),
                "accessible_exergy_mwh": f(
                    energy_mwh * oracle.fx_fuel("natural_gas", "LHV")
                ),
            },
            tolerance=0.5,
            oracle_kind="declared",
            note="1 ktoe = 11.63 GWh; methane LHV factor is declared",
        )
    )
    add(
        case(
            "UNIT-02",
            "test",
            "unit_normalization",
            "unit_conversion",
            {"value": 13.0, "unit": "bar_g", "carrier": "steam"},
            "A boiler nameplate states saturated steam at 13 bar gauge. Report the "
            "absolute pressure in bar and the saturation temperature in C.",
            "dict",
            {
                "pressure_bar_abs": f(oracle.gauge_to_abs_bar(13.0)),
                "saturation_c": f(
                    oracle.steam_saturation_c(oracle.gauge_to_abs_bar(13.0))
                ),
            },
            tolerance=0.01,
            oracle_kind="closed_form",
            note="gauge to absolute adds 1.01325 bar, then IAPWS-IF97 saturation",
        )
    )

    # ---- new: second-law interval check -----------------------------------
    useful = oracle.bin_bounds(100.0, 200.0, 20.0)
    applied = oracle.bin_bounds(60.0, 90.0, 20.0)
    applied_high = 40.0 * float(applied["fx_high"])
    useful_high = 50.0 * float(useful["fx_high"])
    add(
        case(
            "CHAIN-01",
            "dev",
            "chain_second_law",
            "chain_second_law",
            {
                "useful_mwh": 50.0,
                "useful_min_c": 100.0,
                "useful_max_c": 200.0,
                "applied_mwh": 40.0,
                "applied_min_c": 60.0,
                "applied_max_c": 90.0,
                "sink_c": 20.0,
            },
            "A chain records 50 MWh of useful heat in the 100-200 C band feeding an "
            "applied stage of 40 MWh in the 60-90 C band, at T0 = 20 C. Compute the "
            "upper bound of the applied-stage accessible exergy and the upper bound of "
            "the useful-stage accessible exergy, and state whether the applied upper "
            "bound is less than or equal to the useful upper bound. Return "
            "applied_high_mwh, useful_high_mwh, and holds.",
            "dict",
            {
                "applied_high_mwh": f(applied_high),
                "useful_high_mwh": f(useful_high),
                "holds": applied_high <= useful_high,
            },
            tolerance=0.01,
            oracle_kind="closed_form",
            note="V11 interval-aware second-law consistency",
        )
    )
    return cases


def main() -> int:
    cases = build_cases()
    dev = [c["id"] for c in cases if c["split"] == "dev"]
    test = [c["id"] for c in cases if c["split"] == "test"]
    overlap = set(dev) & set(test)
    if overlap:
        raise SystemExit(f"split overlap: {sorted(overlap)}")
    ids = [c["id"] for c in cases]
    if len(ids) != len(set(ids)):
        raise SystemExit("duplicate case ids")

    payload = {
        "benchmark_id": "exergy-qa-v3",
        "version": "3.0.0",
        "spec_version": "0.2",
        "status": "split_release_pending_expert_review",
        "expert_reviewed": False,
        "llm_runs_recorded": 0,
        "review_protocol": "benchmarks/REVIEW_PROTOCOL.md",
        "description": (
            "Exergy QA benchmark with an independently derived answer key, "
            "de-leaked prompts, and a locked held-out split. Expected values come "
            "from rl/src/exergy_rl/oracle.py, which does not import exergy_ledger; "
            "the test suite cross-checks the two implementations to 1e-9 and "
            "rebuilds this file byte for byte."
        ),
        "splits": {
            "dev": {
                "cases": len(dev),
                "ids": dev,
                "policy": "visible; usable for prompt design and training data",
            },
            "test": {
                "cases": len(test),
                "ids": test,
                "policy": "locked; score each checkpoint once, never train on it",
            },
        },
        "provenance": {
            "expected_value_source": "independent_oracle",
            "oracle_module": "rl/src/exergy_rl/oracle.py",
            "oracle_precision_digits": oracle.PRECISION,
            "package_crosscheck": "tests/test_benchmark_v3.py",
            "oracle_kinds": {
                "closed_form": "derived from thermodynamics, independent implementation",
                "declared": "cited preset or SI factor, not derivable",
                "declared_rule": "documented ledger rule, probed against the package",
                "reference_query": "SQL against the published database",
            },
        },
        "corrections_from_v2": [
            "PETELA-04 expected value corrected from 0.932372 to the exact 0.932355",
            "BIN-03 prompt no longer states its own answer",
            "NOT-03 and NOT-04 prompts no longer disclose that the string is wrong",
            "TRAP-01 prompt no longer hints that 1:1 equivalence is rejected",
            "TRAP-02 prompt no longer names the rule that supplies the answer",
            "expected values regenerated by an independent implementation",
        ],
        "cases": cases,
    }
    OUT.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    def digest(rows: list[dict[str, Any]]) -> str:
        blob = json.dumps(rows, indent=2, sort_keys=True).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()

    manifest = {
        "benchmark_id": payload["benchmark_id"],
        "version": payload["version"],
        "case_count": len(cases),
        "splits": {
            "dev": {
                "cases": len(dev),
                "sha256": digest([c for c in cases if c["split"] == "dev"]),
            },
            "test": {
                "cases": len(test),
                "sha256": digest([c for c in cases if c["split"] == "test"]),
            },
        },
        "file_sha256": hashlib.sha256(
            OUT.read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest(),
    }
    MANIFEST.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"wrote {OUT.name}: {len(dev)} dev / {len(test)} test")
    print(f"wrote {MANIFEST.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
