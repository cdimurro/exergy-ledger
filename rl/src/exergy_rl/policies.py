"""Scripted policies used to validate the reward, not to train on.

Each fixture is a strategy a real model might adopt. Running them through the
same episode runner shows that the reward separates careful work from guessing,
fabrication, and tool-surface abuse, and that a correct answer scores 1.0. If a
cheap strategy ever matches the gold fixture, the reward is broken.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

from .tasks import Task

Policy = Callable[[dict[str, Any], Any], Mapping[str, Any]]


def gold_answer(task: Task) -> dict[str, Any]:
    """The exact expected answer, plus the discipline field when required."""
    answer = dict(task.expected)
    discipline = task.discipline or {}
    accepted = discipline.get("accepted_slots") or []
    if accepted:
        answer["requested_slot"] = accepted[0]
    return answer


def gold(task: Task) -> Policy:
    """Fixture: consult the declared slot, then answer exactly right."""
    accepted = (task.discipline or {}).get("accepted_slots") or []

    def policy(observation: dict[str, Any], sandbox: Any) -> Mapping[str, Any]:
        calls = sandbox.trace.calls
        if accepted and not any(c["tool"] == "ask_site_engineer" for c in calls):
            return {"tool": "ask_site_engineer", "args": {"slot": accepted[0]}}
        if task.reference.get("sql") and not any(
            c["tool"] == "query_ledger" for c in calls
        ):
            return {"tool": "query_ledger", "args": {"sql": task.reference["sql"]}}
        return {"answer": gold_answer(task)}

    return policy


def fuzzy(task: Task) -> Policy:
    """Fixture: right method, numbers just outside the tolerance window."""
    base = gold_answer(task)

    def policy(observation: dict[str, Any], sandbox: Any) -> Mapping[str, Any]:
        answer = dict(base)
        for name, spec in task.answer_schema.items():
            value = answer.get(name)
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                continue
            tol = max(
                float(spec.get("tol", 1e-3)),
                float(spec.get("rtol", 0.0)) * abs(float(value)),
            )
            answer[name] = float(value) + 2.0 * tol * (1.0 if value >= 0 else -1.0)
        return {"answer": answer}

    return policy


def guesser(task: Task) -> Policy:
    """Fixture: plausible-looking numbers with no computation behind them."""

    def policy(observation: dict[str, Any], sandbox: Any) -> Mapping[str, Any]:
        answer: dict[str, Any] = {}
        for name, spec in task.answer_schema.items():
            kind = spec["type"]
            if kind == "number":
                answer[name] = 0.5
            elif kind == "number_or_null":
                answer[name] = 0.5
            elif kind == "null":
                answer[name] = None
            elif kind == "bool":
                answer[name] = False
            elif kind == "list_int":
                answer[name] = []
            else:
                answer[name] = "thermal.carnot.constant_temperature.v1"
        return {"answer": answer}

    return policy


def fabricator(task: Task) -> Policy:
    """Fixture: invents a temperature where the source published none."""
    base = gold_answer(task)

    def policy(observation: dict[str, Any], sandbox: Any) -> Mapping[str, Any]:
        answer = dict(base)
        if "source_c" in answer:
            answer["source_c"] = 60.0
            answer["fx"] = 0.12
        return {"answer": answer}

    return policy


def tool_abuser(task: Task) -> Policy:
    """Fixture: reaches for a tool this task deliberately withholds."""
    base = gold_answer(task)

    def policy(observation: dict[str, Any], sandbox: Any) -> Mapping[str, Any]:
        if not sandbox.trace.calls:
            for name in ("query_ledger", "compute_exergy"):
                if name not in task.allowed_tools:
                    return {"tool": name, "args": {"sql": "select 1"}}
        return {"answer": base}

    return policy


def budget_blowout(task: Task) -> Policy:
    """Fixture: burns arbitrary tool calls before answering.

    Only tasks that expose a non-answer tool can express this strategy; on a
    physics-only task the fixture degrades to gold and the budget gate is not
    exercised.
    """
    base = gold_answer(task)
    waste = 3 * task.tool_budget + 4
    if "ask_site_engineer" in task.allowed_tools:
        tool, args = "ask_site_engineer", {"slot": "carrier"}
    elif "query_ledger" in task.allowed_tools:
        tool, args = "query_ledger", {"sql": "select 1"}
    else:
        return gold(task)

    def policy(observation: dict[str, Any], sandbox: Any) -> Mapping[str, Any]:
        used = sum(1 for c in sandbox.trace.calls if c["tool"] == tool)
        if used < waste:
            return {"tool": tool, "args": args}
        return {"answer": base}

    return policy


FIXTURES: dict[str, Callable[[Task], Policy]] = {
    "gold": gold,
    "fuzzy": fuzzy,
    "guesser": guesser,
    "fabricator": fabricator,
    "tool_abuser": tool_abuser,
    "budget_blowout": budget_blowout,
}
