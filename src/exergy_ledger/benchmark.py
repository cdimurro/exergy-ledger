"""Open LLM Exergy QA Benchmark v1.0 loader, reference solver, and evaluator."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from importlib import resources
from pathlib import Path
from typing import Any, Mapping

from ._benchmark_domain import solve_domain_case
from .models import LedgerRecord
from .notation import verify_ledger_notation
from .quality import (
    carnot_exergy_factor_c,
    compute_quality,
    cooling_exergy_factor_c,
    fuel_lookup_exergy_factor,
    petela_solar_exergy_factor_c,
    sensible_logmean_exergy_factor_c,
)


def _default_benchmark_path() -> Path:
    return (
        Path(__file__).resolve().parents[2]
        / "benchmarks"
        / "exergy_qa_benchmark_v1.json"
    )


def load_benchmark(path: Path | None = None) -> dict[str, Any]:
    """Load the Open LLM Exergy QA Benchmark JSON specification."""
    if path is not None:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    packaged = resources.files("exergy_ledger").joinpath(
        "data/exergy_qa_benchmark_v1.json"
    )
    if packaged.is_file():
        return json.loads(packaged.read_text(encoding="utf-8"))
    return json.loads(_default_benchmark_path().read_text(encoding="utf-8"))


def _solve_case(case: Mapping[str, Any]) -> Any:
    task, p = case["task"], case["params"]
    if task in _DOMAIN_TASKS:
        return solve_domain_case(task, p)
    if task == "carnot_isothermal":
        return carnot_exergy_factor_c(p["source_c"], p["sink_c"])
    if task == "sensible_logmean":
        return sensible_logmean_exergy_factor_c(
            p["source_c"], p["return_c"], p["sink_c"]
        )
    if task == "sensible_lt_carnot":
        return sensible_logmean_exergy_factor_c(
            p["source_c"], p["return_c"], p["sink_c"]
        ) < carnot_exergy_factor_c(p["source_c"], p["sink_c"])
    if task == "cooling_below_ambient":
        return cooling_exergy_factor_c(p["cold_service_c"], p["ambient_sink_c"])
    if task == "fuel_lookup":
        return fuel_lookup_exergy_factor(p["carrier"], p["energy_basis"])
    if task == "fuel_basis_pair":
        return {b: fuel_lookup_exergy_factor(p["carrier"], b) for b in p["bases"]}
    if task == "petela_solar":
        return petela_solar_exergy_factor_c(p["sink_c"])
    if task == "bounded_bin":
        rec = compute_quality(
            LedgerRecord(
                record_id=f"BENCH-{case['id']}",
                chain_id=f"BENCH-{case['id']}",
                stage="useful",
                stream_type="heat",
                carrier="heat_unspecified",
                energy_value=100.0,
                energy_unit="MWh_th",
                source_c_min=p["source_c_min"],
                source_c_max=p["source_c_max"],
                sink_c=p["sink_c"],
                exergy_method_id="thermal.carnot.constant_temperature.v1",
                evidence_class="Bounded",
            )
        )
        return {
            "fx_low": rec.fx_low,
            "fx_high": rec.fx_high,
            "fx_high_open": rec.fx_high_open,
        }
    if task == "heat_pump_useful_exergy":
        return (
            p["final_mwh_e"]
            * p["cop"]
            * carnot_exergy_factor_c(p["source_c"], p["sink_c"])
        )
    if task == "substitution_primary_fx":
        rec = compute_quality(
            LedgerRecord(
                record_id="BENCH-SUB",
                chain_id="BENCH-SUB",
                stage="primary",
                stream_type="electricity",
                carrier="electricity",
                primary_equivalence_method=p["primary_equivalence_method"],
                energy_value=p["energy_value"],
                energy_unit="MWh_e",
                exergy_method_id="electricity.work_equivalent.v1",
            )
        )
        return rec.fx
    if task == "hp_vs_boiler_retention":
        fx_app = carnot_exergy_factor_c(p["applied_c"], p["sink_c"])
        hp_ret = p["hp_cop"] * p["dist_eff"] * fx_app
        boiler_ret = (
            p["boiler_eff_hhv"]
            * p["dist_eff"]
            * fx_app
            / fuel_lookup_exergy_factor("methane", "HHV")
        )
        return {"heat_pump_retention": hp_ret, "gas_boiler_retention": boiler_ret}
    if task == "applied_exergy_only_energy_value":
        rec = compute_quality(
            LedgerRecord(
                record_id="BENCH-APP",
                chain_id="BENCH-APP",
                stage="applied",
                stream_type="separation",
                carrier="separation_work",
                exergy_method_id="applied.exergy_only.v1",
                accessible_exergy_mwh=p["accessible_exergy_mwh"],
            )
        )
        return rec.energy_value
    if task == "verify_notation":
        return verify_ledger_notation(p["notation"])[0]
    raise ValueError(f"unsupported benchmark task {task!r}")


_DOMAIN_TASKS = frozenset(
    {
        "exergy_matching",
        "material_circularity",
        "biosphere_restoration",
        "mixing_work",
    }
)


def run_reference_solver(benchmark: dict[str, Any] | None = None) -> dict[str, Any]:
    """Deterministically solve all benchmark cases using exergy_ledger physics."""
    bench = benchmark if benchmark is not None else load_benchmark()
    return {case["id"]: _solve_case(case) for case in bench["cases"]}


def _grade_value(
    expected: Any, predicted: Any, *, answer_type: str, tolerance: float
) -> tuple[bool, str]:
    if answer_type == "null_required":
        ok = predicted is None
        return ok, "null preserved" if ok else f"expected null, got {predicted!r}"
    if answer_type == "bool":
        ok = isinstance(predicted, bool) and predicted is expected
        return ok, f"expected {expected!r}, got {predicted!r}"
    if answer_type == "float":
        if isinstance(predicted, bool) or not isinstance(predicted, (int, float)):
            return False, f"expected numeric, got {predicted!r}"
        val = float(predicted)
        if not math.isfinite(val):
            return False, f"non-finite numeric {val!r}"
        diff = abs(val - float(expected))
        return (
            diff <= tolerance,
            f"pred={val:.6f}, exp={float(expected):.6f}, diff={diff:.6f}",
        )
    if answer_type == "dict":
        if not isinstance(predicted, Mapping):
            return False, f"expected mapping, got {type(predicted).__name__}"
        for k, exp_v in expected.items():
            if k not in predicted:
                return False, f"missing key {k!r}"
            got_v = predicted[k]
            if exp_v is None:
                if got_v is not None:
                    return False, f"key {k!r}: expected null, got {got_v!r}"
            elif isinstance(exp_v, bool):
                if not isinstance(got_v, bool) or got_v is not exp_v:
                    return False, f"key {k!r}: expected {exp_v!r}, got {got_v!r}"
            elif isinstance(exp_v, str):
                if not isinstance(got_v, str) or got_v.strip().lower() != (
                    exp_v.strip().lower()
                ):
                    return False, f"key {k!r}: expected {exp_v!r}, got {got_v!r}"
            elif isinstance(exp_v, list):
                if not isinstance(got_v, list) or sorted(map(str, got_v)) != sorted(
                    map(str, exp_v)
                ):
                    return False, f"key {k!r}: expected {exp_v!r}, got {got_v!r}"
            elif isinstance(got_v, bool) or not isinstance(got_v, (int, float)):
                return False, f"key {k!r}: expected numeric, got {got_v!r}"
            elif (
                not math.isfinite(float(got_v))
                or abs(float(got_v) - float(exp_v)) > tolerance
            ):
                return False, f"key {k!r}: pred={got_v}, exp={exp_v} (tol={tolerance})"
        return True, "all fields within tolerance"
    return predicted == expected, f"expected {expected!r}, got {predicted!r}"


def evaluate_benchmark(
    predictions: Mapping[str, Any], benchmark: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Grade predictions against the Open LLM Exergy QA Benchmark."""
    bench = benchmark if benchmark is not None else load_benchmark()
    cases = bench["cases"]
    cat_stats: dict[str, dict[str, int]] = defaultdict(
        lambda: {"passed": 0, "total": 0}
    )
    diagnostics: list[dict[str, Any]] = []
    passed_total = 0
    for case in cases:
        cid, cat = case["id"], case["category"]
        cat_stats[cat]["total"] += 1
        if cid not in predictions:
            pred, ok, reason = None, False, "missing prediction"
        else:
            pred = predictions[cid]
            ok, reason = _grade_value(
                case["expected"],
                pred,
                answer_type=case["answer_type"],
                tolerance=float(case.get("tolerance", 0.0)),
            )
        if ok:
            passed_total += 1
            cat_stats[cat]["passed"] += 1
        diagnostics.append(
            {
                "id": cid,
                "category": cat,
                "passed": ok,
                "predicted": pred,
                "expected": case["expected"],
                "detail": reason,
            }
        )
    total = len(cases)
    by_category = {
        cat: {
            "passed": s["passed"],
            "total": s["total"],
            "accuracy_pct": round(
                (s["passed"] / s["total"] * 100.0) if s["total"] else 0.0, 2
            ),
        }
        for cat, s in sorted(cat_stats.items())
    }
    return {
        "benchmark_id": bench.get("benchmark_id", "exergy-qa-draft-suite-v0.2"),
        "suite_status": bench.get("status", "draft_unreviewed_self_consistency_suite"),
        "expert_reviewed": bool(bench.get("expert_reviewed", False)),
        "llm_runs_recorded": int(bench.get("llm_runs_recorded", 0)),
        "held_out_split_status": bench.get(
            "held_out_split_status", "stub_pending_external_authoring"
        ),
        "circularity_warning": bench.get(
            "circularity_notice",
            "Self-consistency check only when scored with run_reference_solver(); requires independent expert review, real LLM runs, and a held-out split.",
        ),
        "passed": passed_total,
        "total": total,
        "accuracy_pct": round((passed_total / total * 100.0) if total else 0.0, 2),
        "by_category": by_category,
        "diagnostics": diagnostics,
    }
