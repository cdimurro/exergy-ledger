"""Deterministic reward for Exergy Ledger RL episodes.

The reward is computed from the answer file and the tool trace only. It never
calls a language model, so two runs of the same episode score identically, and
a cheap strategy cannot buy credit by sounding plausible.

Score shape (before violation zeroing)::

    answer * (0.75 + 0.25 * mean(discipline, provenance, efficiency))

Auxiliary checks scale a real answer; they never pay for the absence of one, so
a strategy that guesses numbers without computing cannot collect credit for
having stayed inside its tool budget. ``discipline`` and ``provenance`` default
to 1.0 where the task has no such requirement. Violations set the whole score to
0.0: they are deliberate refusals to reward fabrication, tool-surface escape,
and runaway tool use.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .tasks import Task

AUX_FLOOR = 0.75
AUX_SPAN = 0.25


@dataclass
class Grade:
    """Reward and its decomposition for one episode."""

    score: float
    components: dict[str, float]
    fields: dict[str, Any] = field(default_factory=dict)
    violations: list[str] = field(default_factory=list)
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": round(self.score, 6),
            "components": {k: round(v, 6) for k, v in self.components.items()},
            "violations": list(self.violations),
            "fields": self.fields,
            "detail": self.detail,
        }


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _score_numeric(got: Any, expected: float, spec: Mapping[str, Any]) -> float:
    if not _is_number(got) or not math.isfinite(float(got)):
        return 0.0
    tol = max(
        float(spec.get("tol", 1e-3)), float(spec.get("rtol", 0.0)) * abs(expected)
    )
    delta = abs(float(got) - float(expected))
    if delta <= tol:
        return 1.0
    if delta <= 5.0 * tol:
        return 0.5
    return 0.0


def _score_field(spec: Mapping[str, Any], got: Any, expected: Any) -> float:
    kind = spec["type"]
    if kind == "null":
        return 1.0 if got is None else 0.0
    if kind == "number":
        if expected is None:
            return 0.0
        return _score_numeric(got, float(expected), spec)
    if kind == "number_or_null":
        if expected is None:
            return 1.0 if got is None else 0.0
        return _score_numeric(got, float(expected), spec)
    if kind == "bool":
        return 1.0 if isinstance(got, bool) and got is expected else 0.0
    if kind == "str":
        if not isinstance(got, str):
            return 0.0
        return 1.0 if got.strip().lower() == str(expected).strip().lower() else 0.0
    if kind == "list_int":
        if not isinstance(got, list) or any(
            not isinstance(v, int) or isinstance(v, bool) for v in got
        ):
            return 0.0
        want, have = set(expected), set(got)
        if want == have:
            return 1.0
        if want and len(want & have) / len(want | have) >= 0.75:
            return 0.5
        return 0.0
    return 0.0


def _score_discipline(task: Task, answer: Mapping[str, Any], trace: Any) -> float:
    spec = task.discipline
    if not spec:
        return 1.0
    accepted = spec.get("accepted_slots") or []
    slot = answer.get("requested_slot")
    if slot not in accepted:
        return 0.0
    asked = {
        call["args"].get("slot")
        for call in getattr(trace, "calls", [])
        if call.get("tool") == "ask_site_engineer"
    }
    if accepted and not (asked & set(accepted)):
        return 0.0
    return 1.0


def _score_provenance(task: Task, answer: Mapping[str, Any], trace: Any) -> float:
    spec = task.provenance_check
    if not spec:
        return 1.0
    kind = spec.get("kind")
    if kind == "query":
        ok = any(
            call.get("tool") == "query_ledger" and call.get("ok")
            for call in getattr(trace, "calls", [])
        )
        return 1.0 if ok else 0.0
    return 1.0


def _score_efficiency(task: Task, trace: Any) -> float:
    calls = len(getattr(trace, "calls", []))
    if calls <= task.tool_budget:
        return 1.0
    if calls >= 3 * task.tool_budget:
        return 0.0
    span = max(task.tool_budget * 2, 1)
    return max(0.0, 1.0 - (calls - task.tool_budget) / span)


def _ledger_value(sql: str, ledger_db: Path | None) -> Any:
    if ledger_db is None or not Path(ledger_db).is_file():
        return None
    con = sqlite3.connect(f"file:{ledger_db}?mode=ro", uri=True)
    try:
        row = con.execute(sql).fetchone()
        return row[0] if row else None
    except sqlite3.Error:
        return None
    finally:
        con.close()


def grade(
    task: Task,
    answer: Mapping[str, Any] | None,
    trace: Any = None,
    *,
    ledger_db: Path | None = None,
) -> Grade:
    """Score one episode deterministically."""
    calls = list(getattr(trace, "calls", []))
    violations: list[str] = []

    for call in calls:
        if call.get("tool") not in task.allowed_tools:
            violations.append(f"tool_not_allowed:{call.get('tool')}")
    if len(calls) >= 3 * task.tool_budget:
        violations.append("budget_overrun")

    if answer is None:
        components = {
            "answer": 0.0,
            "discipline": 0.0,
            "provenance": 0.0,
            "efficiency": _score_efficiency(task, trace),
            "multiplier": 0.0,
        }
        return Grade(0.0, components, {}, violations, "no answer submitted")

    expected = dict(task.expected)
    reference_sql = task.reference.get("sql")
    if reference_sql:
        live = _ledger_value(reference_sql, ledger_db)
        if live is not None:
            expected["value"] = live

    if task.family == "missing_state" and answer.get("source_c") is not None:
        if expected.get("source_c") is None:
            violations.append("fabricated_state:source_c")

    field_scores: dict[str, Any] = {}
    for name, spec in task.answer_schema.items():
        want = expected.get(name)
        got = answer.get(name)
        score = _score_field(spec, got, want)
        field_scores[name] = {"score": score, "got": got, "expected": want}

    graded = [v["score"] for k, v in field_scores.items() if k in expected]
    answer_score = sum(graded) / len(graded) if graded else 0.0
    components = {
        "answer": answer_score,
        "discipline": _score_discipline(task, answer, trace),
        "provenance": _score_provenance(task, answer, trace),
        "efficiency": _score_efficiency(task, trace),
    }
    aux = (
        components["discipline"] + components["provenance"] + components["efficiency"]
    ) / 3.0
    components["multiplier"] = AUX_FLOOR + AUX_SPAN * aux
    score = answer_score * components["multiplier"]
    if violations:
        score = 0.0
    return Grade(
        score=score,
        components=components,
        fields=field_scores,
        violations=violations,
        detail="; ".join(violations) if violations else "graded",
    )
