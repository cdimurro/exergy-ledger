"""The v3 benchmark must be reproducible, independent, split, and leak-free."""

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
BENCH_PATH = ROOT / "benchmarks" / "exergy_qa_benchmark_v3.json"
MANIFEST_PATH = ROOT / "benchmarks" / "BENCHMARK_MANIFEST.json"
V1_PUBLIC = ROOT / "benchmarks" / "exergy_qa_benchmark_v1.json"
V1_PACKAGED = ROOT / "src" / "exergy_ledger" / "data" / "exergy_qa_benchmark_v1.json"

BENCH = json.loads(BENCH_PATH.read_text(encoding="utf-8"))
MANIFEST = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
CASES = BENCH["cases"]


def _builder():
    sys.path.insert(0, str(ROOT / "rl" / "scripts"))
    try:
        import build_benchmark_v3
    finally:
        sys.path.pop(0)
    return build_benchmark_v3


def _digest(rows: list[dict[str, Any]]) -> str:
    blob = json.dumps(rows, indent=2, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def test_benchmark_rebuilds_byte_for_byte() -> None:
    rebuilt = _builder().build_cases()
    assert json.dumps(rebuilt, indent=2, sort_keys=True) == json.dumps(
        CASES, indent=2, sort_keys=True
    )


def test_manifest_hashes_match_the_cases() -> None:
    for split in ("dev", "test"):
        rows = [c for c in CASES if c["split"] == split]
        recorded = MANIFEST["splits"][split]
        assert recorded["cases"] == len(rows)
        assert recorded["sha256"] == _digest(rows)
    assert (
        MANIFEST["file_sha256"]
        == hashlib.sha256(BENCH_PATH.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    )


def test_splits_are_disjoint_and_populated() -> None:
    dev = {c["id"] for c in CASES if c["split"] == "dev"}
    test = {c["id"] for c in CASES if c["split"] == "test"}
    assert dev and test
    assert not dev & test
    assert set(BENCH["splits"]["dev"]["ids"]) == dev
    assert set(BENCH["splits"]["test"]["ids"]) == test
    assert len({c["id"] for c in CASES}) == len(CASES)


def test_no_prompt_states_its_answer() -> None:
    for case in CASES:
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
    forbidden = ("tampered", "incorrect", "wrong value", "is false", "is true")
    for case in CASES:
        lowered = case["prompt"].lower()
        for token in forbidden:
            assert token not in lowered, (case["id"], token)


def test_closed_form_cases_match_the_oracle() -> None:
    """Re-derive every derived answer independently of the stored JSON."""
    for case in CASES:
        task, p = case["task"], case["params"]
        expected = case["expected"]
        if task == "carnot_isothermal":
            want = oracle.fx_isothermal(p["source_c"], p["sink_c"])
        elif task == "sensible_logmean":
            want = oracle.fx_sensible(p["source_c"], p["return_c"], p["sink_c"])
        elif task == "cooling_below_ambient":
            want = oracle.fx_cooling(p["cold_service_c"], p["ambient_sink_c"])
        elif task == "petela_solar":
            want = oracle.fx_petela(p["sink_c"])
        elif task == "fuel_lookup":
            want = oracle.fx_fuel(p["carrier"], p["energy_basis"])
        elif task == "bounded_bin":
            want = oracle.bin_bounds(p["source_c_min"], p["source_c_max"], p["sink_c"])
            want = {
                k: (None if v is None else round(float(v), 9)) for k, v in want.items()
            }
        elif task == "heat_pump_useful_exergy":
            want = (
                p["final_mwh_e"]
                * p["cop"]
                * oracle.fx_isothermal(p["source_c"], p["sink_c"])
            )
        else:
            continue
        if isinstance(want, dict):
            for key, value in want.items():
                if value is None:
                    assert expected[key] is None, case["id"]
                else:
                    assert expected[key] == pytest.approx(value, abs=1e-9), (
                        case["id"],
                        key,
                    )
        else:
            assert expected == pytest.approx(want, abs=1e-9), case["id"]


def test_package_reproduces_the_benchmark() -> None:
    """The package's own solver must reach the oracle's answers."""
    supported = {
        "carnot_isothermal",
        "sensible_logmean",
        "sensible_lt_carnot",
        "cooling_below_ambient",
        "fuel_lookup",
        "fuel_basis_pair",
        "petela_solar",
        "bounded_bin",
        "heat_pump_useful_exergy",
        "substitution_primary_fx",
        "hp_vs_boiler_retention",
        "applied_exergy_only_energy_value",
        "verify_notation",
    }
    subset = [c for c in CASES if c["task"] in supported]
    assert len(subset) >= 25
    solved = run_reference_solver({"cases": subset})
    for case in subset:
        got, want = solved[case["id"]], case["expected"]
        if want is None:
            assert got is None, case["id"]
        elif isinstance(want, bool):
            assert got is want, case["id"]
        elif isinstance(want, dict):
            for key, value in want.items():
                if value is None:
                    assert got[key] is None, (case["id"], key)
                elif isinstance(value, bool):
                    assert got[key] is value, (case["id"], key)
                else:
                    assert got[key] == pytest.approx(value, abs=1e-4), (case["id"], key)
        else:
            assert got == pytest.approx(want, abs=1e-4), case["id"]


def test_provenance_kinds_are_declared() -> None:
    allowed = {"closed_form", "declared", "declared_rule", "reference_query"}
    for case in CASES:
        assert case["oracle"] in allowed, case["id"]
        assert case["category"]
        if case["oracle"] == "closed_form":
            assert case.get("provenance_note"), case["id"]


def test_benchmark_admits_it_is_unreviewed() -> None:
    assert BENCH["expert_reviewed"] is False
    assert BENCH["status"] == "split_release_pending_expert_review"
    assert BENCH["review_protocol"] == "benchmarks/REVIEW_PROTOCOL.md"


def test_v1_copies_are_identical_and_de_leaked() -> None:
    assert V1_PUBLIC.read_bytes() == V1_PACKAGED.read_bytes()
    data = json.loads(V1_PUBLIC.read_text(encoding="utf-8"))
    assert len(data["cases"]) == 25
    for case in data["cases"]:
        lowered = case["prompt"].lower()
        assert "tampered" not in lowered, case["id"]
        assert "fx_low >=" not in case["prompt"], case["id"]
        assert "rejecting 1:1" not in case["prompt"], case["id"]
        assert "under rule v18" not in lowered, case["id"]
