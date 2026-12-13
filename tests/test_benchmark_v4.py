"""Benchmark v4: reproducible, backward compatible with v3, split, and leak-free."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from exergy_rl import oracle

from exergy_ledger.benchmark import run_reference_solver

ROOT = Path(__file__).resolve().parents[1]
V3_PATH = ROOT / "benchmarks" / "exergy_qa_benchmark_v3.json"
V4_PATH = ROOT / "benchmarks" / "exergy_qa_benchmark_v4.json"
MANIFEST_PATH = ROOT / "benchmarks" / "BENCHMARK_MANIFEST.json"

V3 = json.loads(V3_PATH.read_text(encoding="utf-8"))
V4 = json.loads(V4_PATH.read_text(encoding="utf-8"))
MANIFEST = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
CASES = V4["cases"]
V3_CASES = V3["cases"]
NEW_CASES = CASES[len(V3_CASES) :]
DOMAIN_TASKS = (
    "exergy_matching",
    "material_circularity",
    "biosphere_restoration",
    "mixing_work",
)


def _builder():
    sys.path.insert(0, str(ROOT / "rl" / "scripts"))
    try:
        import build_benchmark_v4
    finally:
        sys.path.pop(0)
    return build_benchmark_v4


def _digest(rows: list[dict[str, Any]]) -> str:
    blob = json.dumps(rows, indent=2, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def test_v3_is_untouched_and_embedded_verbatim() -> None:
    assert CASES[: len(V3_CASES)] == V3_CASES
    assert MANIFEST["benchmark_id"] == "exergy-qa-v3"
    assert MANIFEST["version"] == "3.0.0"
    assert V4["supersedes"] == "exergy-qa-v3"


def test_benchmark_rebuilds_byte_for_byte() -> None:
    rebuilt = _builder().build_cases()
    assert json.dumps(rebuilt, indent=2, sort_keys=True) == json.dumps(
        CASES, indent=2, sort_keys=True
    )


def test_manifest_records_both_benchmarks() -> None:
    entry = MANIFEST["benchmarks"]["exergy-qa-v4"]
    assert MANIFEST["benchmarks"]["exergy-qa-v3"]["version"] == "3.0.0"
    assert entry["case_count"] == len(CASES)
    for split in ("dev", "test"):
        rows = [c for c in CASES if c["split"] == split]
        assert entry["splits"][split]["cases"] == len(rows)
        assert entry["splits"][split]["sha256"] == _digest(rows)
    assert (
        entry["file_sha256"]
        == hashlib.sha256(V4_PATH.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    )


def test_splits_are_disjoint_and_ids_unique() -> None:
    dev = {c["id"] for c in CASES if c["split"] == "dev"}
    test = {c["id"] for c in CASES if c["split"] == "test"}
    assert dev and test and not dev & test
    assert set(V4["splits"]["dev"]["ids"]) == dev
    assert set(V4["splits"]["test"]["ids"]) == test
    assert len({c["id"] for c in CASES}) == len(CASES)


def test_three_new_families_are_present() -> None:
    families = {c["category"] for c in NEW_CASES}
    for family in ("exergy_matching", "material_circularity", "biosphere_restoration"):
        assert family in families, family
    assert len({c["task"] for c in NEW_CASES} & set(DOMAIN_TASKS)) >= 3


def test_no_prompt_states_its_answer() -> None:
    for case in NEW_CASES:
        givens = {
            round(float(v), 9)
            for v in case["params"].values()
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        }
        expected = case["expected"]
        values = expected.values() if isinstance(expected, dict) else [expected]
        for value in values:
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                continue
            if round(float(value), 9) in givens:
                continue
            for digits in (3, 4, 5):
                assert f"{float(value):.{digits}f}" not in case["prompt"], case["id"]


def test_no_prompt_discloses_its_verdict() -> None:
    for case in NEW_CASES:
        lowered = case["prompt"].lower()
        for token in ("tampered", "incorrect", "wrong value", "is false", "is true"):
            assert token not in lowered, (case["id"], token)


def test_domain_cases_match_the_oracle() -> None:
    """Re-derive every new answer independently of the stored JSON."""
    for case in NEW_CASES:
        p, expected, task = case["params"], case["expected"], case["task"]
        if task == "exergy_matching":
            x_out = p["q_mwh"] * oracle.fx_isothermal(p["t_demand_c"], p["sink_c"])
            boiler = oracle.exergy_destroyed_mwh(
                p["q_mwh"] / p["boiler_eff"] * oracle.fx_fuel("natural_gas", "LHV"),
                x_out,
            )
            waste = oracle.exergy_destroyed_mwh(
                p["q_mwh"] * oracle.fx_isothermal(p["waste_supply_c"], p["sink_c"]),
                x_out,
            )
            want = {
                "boiler_exergy_destroyed_mwh": boiler,
                "waste_exergy_destroyed_mwh": waste,
                "boiler_entropy_generated_mj_per_k": oracle.entropy_generated_mj_per_k(
                    boiler, p["sink_c"]
                ),
                "waste_entropy_generated_mj_per_k": oracle.entropy_generated_mj_per_k(
                    waste, p["sink_c"]
                ),
            }
        elif task == "material_circularity":
            v = oracle.ideal_mixing_mwh_per_t(
                p["virgin_grade_wt_pct"],
                p["molar_mass_g_per_mol"],
                p["matrix_g_per_mol"],
                p["sink_c"],
            )
            s = oracle.ideal_mixing_mwh_per_t(
                p["secondary_grade_wt_pct"],
                p["molar_mass_g_per_mol"],
                p["matrix_g_per_mol"],
                p["sink_c"],
            )
            vp = v / (p["virgin_grade_wt_pct"] / 100.0)
            sp = s / (p["secondary_grade_wt_pct"] / 100.0)
            want = {
                "virgin_floor_mwh_ex_per_t": v,
                "secondary_floor_mwh_ex_per_t": s,
                "virgin_per_material_mwh_ex_per_t": vp,
                "secondary_per_material_mwh_ex_per_t": sp,
            }
        elif task == "biosphere_restoration" and "incident_solar_mwh" in p:
            fx = oracle.fx_petela(p["sink_c"])
            want = {"solar_fx": fx, "captured_exergy_mwh": p["incident_solar_mwh"] * fx}
        elif task == "biosphere_restoration" and "moles_per_unit" in p:
            floor = oracle.restoration_floor_mwh(
                p["moles_per_unit"],
                p["concentration_in_ppm"],
                p["concentration_out_ppm"],
                p["sink_c"],
            )
            want = {
                "floor_mwh": floor,
                "second_law_efficiency": min(1.0, floor / p["empirical_mwh"]),
            }
        elif task == "mixing_work":
            want = {
                "value": oracle.restoration_floor_mwh(
                    1.0,
                    p["concentration_in_ppm"],
                    p["concentration_out_ppm"],
                    p["sink_c"],
                )
            }
            assert expected == pytest.approx(want["value"], abs=1e-9), case["id"]
            continue
        else:
            continue
        for key, value in want.items():
            assert expected[key] == pytest.approx(value, abs=1e-6), (case["id"], key)


def test_package_solves_the_new_cases() -> None:
    solved = run_reference_solver({"cases": NEW_CASES})
    for case in NEW_CASES:
        got, want = solved[case["id"]], case["expected"]
        if isinstance(want, dict):
            for key, value in want.items():
                if value is None:
                    assert got[key] is None, (case["id"], key)
                elif isinstance(value, bool):
                    assert got[key] is value, (case["id"], key)
                elif isinstance(value, str):
                    assert got[key] == value, (case["id"], key)
                else:
                    assert got[key] == pytest.approx(value, abs=1e-5), (case["id"], key)
        else:
            assert got == pytest.approx(want, abs=1e-9), case["id"]


def test_v4_stays_unreviewed_and_declares_provenance() -> None:
    assert V4["expert_reviewed"] is False
    assert V4["status"] == "split_release_pending_expert_review"
    allowed = {"closed_form", "declared", "declared_rule", "reference_query"}
    for case in NEW_CASES:
        assert case["oracle"] in allowed, case["id"]
        if case["oracle"] == "closed_form":
            assert case.get("provenance_note"), case["id"]
