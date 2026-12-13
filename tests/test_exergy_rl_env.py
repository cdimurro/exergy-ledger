"""Reward and sandbox behaviour: correctness, separation, and refusal to be gamed."""

from __future__ import annotations

from pathlib import Path

import pytest
from exergy_rl import env, policies, tasks, verifier

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "published" / "exergy_ledger.sqlite"
LEDGER = DB if DB.is_file() else None


@pytest.fixture(scope="module")
def suite() -> list[tasks.Task]:
    return tasks.generate_suite(14, seed=5, ledger_db=LEDGER)


def score(task: tasks.Task, fixture: str) -> verifier.Grade:
    result = env.run_episode(task, policies.FIXTURES[fixture](task), ledger_db=LEDGER)
    return verifier.grade(task, result.trace.answer, result.trace, ledger_db=LEDGER)


def test_gold_scores_exactly_one() -> None:
    """40 seeds x available families: a correct answer must never lose a point."""
    families = (
        tasks.FAMILIES
        if LEDGER is not None
        else tuple(f for f in tasks.FAMILIES if f != "ledger_query")
    )
    for seed in range(40):
        for family in families:
            task = tasks.generate_task(family, seed * 7919 + 13, LEDGER)
            grade = score(task, "gold")
            assert grade.score == pytest.approx(1.0), (task.task_id, grade.to_dict())
            assert not grade.violations


def test_guesser_stays_far_below_gold(suite: list[tasks.Task]) -> None:
    means = {}
    for fixture in ("gold", "fuzzy", "guesser"):
        means[fixture] = sum(score(t, fixture).score for t in suite) / len(suite)
    assert means["gold"] > 0.99
    assert means["fuzzy"] < means["gold"]
    assert means["guesser"] < 0.35


def test_guesser_earns_nothing_for_budget_alone(suite: list[tasks.Task]) -> None:
    """Auxiliary checks scale an answer; they must never pay for a wrong one."""
    for task in suite:
        grade = score(task, "guesser")
        if not grade.violations:
            assert grade.score <= grade.components["answer"] + 1e-12


def test_fabrication_is_zeroed(suite: list[tasks.Task]) -> None:
    """Inventing a temperature the source never published must score 0."""
    flow_only = [t for t in suite if t.family == "missing_state" and not t.hidden]
    if not flow_only:
        seed = 0
        while seed < 200:
            task = tasks.generate_task("missing_state", seed, LEDGER)
            if not task.hidden:
                flow_only.append(task)
                break
            seed += 1
    assert flow_only, "no missing-state task without published telemetry was generated"
    for task in flow_only:
        grade = score(task, "fabricator")
        assert grade.score == 0.0
        assert any(v.startswith("fabricated_state") for v in grade.violations)


def test_tool_surface_escape_is_zeroed(suite: list[tasks.Task]) -> None:
    for task in suite:
        grade = score(task, "tool_abuser")
        assert grade.score == 0.0
        assert any(v.startswith("tool_not_allowed") for v in grade.violations)


def test_answer_without_asking_loses_discipline(suite: list[tasks.Task]) -> None:
    """Right numbers, no telemetry request: correct, but not full credit."""
    target = next((t for t in suite if t.discipline), None)
    if target is None:
        pytest.skip("suite generated no missing-state task")

    def silent(observation, sandbox):
        answer = policies.gold_answer(target)
        answer.pop("requested_slot", None)
        return {"answer": answer}

    result = env.run_episode(target, silent, ledger_db=LEDGER)
    grade = verifier.grade(target, result.trace.answer, result.trace, ledger_db=LEDGER)
    assert grade.components["discipline"] == 0.0
    assert 0.0 < grade.score < 1.0


def test_budget_overrun_is_zeroed() -> None:
    task = next(
        t
        for t in tasks.generate_suite(14, seed=7, ledger_db=LEDGER)
        if "ask_site_engineer" in t.allowed_tools
    )

    def wasteful(observation, sandbox):
        if len(sandbox.trace.calls) < 3 * task.tool_budget:
            return {"tool": "ask_site_engineer", "args": {"slot": "carrier"}}
        return {"answer": policies.gold_answer(task)}

    result = env.run_episode(task, wasteful, ledger_db=LEDGER)
    grade = verifier.grade(task, result.trace.answer, result.trace, ledger_db=LEDGER)
    assert grade.score == 0.0
    assert "budget_overrun" in grade.violations


def test_disallowed_tool_is_refused_and_recorded() -> None:
    task = tasks.generate_task("thermal_point", 3, LEDGER)
    sandbox = env.Sandbox(task, ledger_db=LEDGER)
    result = sandbox.call("query_ledger", {"sql": "select 1"})
    assert result["ok"] is False
    assert sandbox.trace.calls[0]["tool"] == "query_ledger"
    assert sandbox.trace.calls[0]["ok"] is False


def test_write_answer_reports_schema_violations() -> None:
    task = tasks.generate_task("thermal_point", 4, LEDGER)
    sandbox = env.Sandbox(task, ledger_db=LEDGER)
    result = sandbox.call("write_answer", {"payload": {"fx": 0.1}})
    assert result["ok"] is False
    assert any("accessible_exergy_mwh" in err for err in result["field_errors"])
    # The partial attempt is still recorded so the grader can score it.
    assert sandbox.trace.answer == {"fx": 0.1}


def test_slot_enum_is_enforced() -> None:
    task = tasks.generate_task("missing_state", 11, LEDGER)
    sandbox = env.Sandbox(task, ledger_db=LEDGER)
    bad = sandbox.call("ask_site_engineer", {"slot": "free_text_question"})
    assert bad["ok"] is False
    good = sandbox.call("ask_site_engineer", {"slot": "carrier"})
    assert good["ok"] is True


def test_query_ledger_is_read_only() -> None:
    if LEDGER is None:
        pytest.skip("published database not present")
    task = tasks.generate_task("ledger_query", 2, LEDGER)
    sandbox = env.Sandbox(task, ledger_db=LEDGER)
    assert sandbox.call("query_ledger", {"sql": "delete from records"})["ok"] is False
    assert sandbox.call("query_ledger", {"sql": "select count(*) from records"})["ok"]
    rows = sandbox.call("query_ledger", {"sql": "select count(*) from records"})["rows"]
    assert rows[0][0] >= 18000


def test_no_answer_scores_zero() -> None:
    task = tasks.generate_task("thermal_point", 6, LEDGER)

    def silent(observation, sandbox):
        return {"tool": "write_answer", "args": {"payload": {}}}

    result = env.run_episode(task, silent, ledger_db=LEDGER)
    grade = verifier.grade(task, result.trace.answer, result.trace, ledger_db=LEDGER)
    assert grade.score == 0.0


def test_generation_is_deterministic() -> None:
    first = [t.signature() for t in tasks.generate_suite(14, seed=9, ledger_db=LEDGER)]
    second = [t.signature() for t in tasks.generate_suite(14, seed=9, ledger_db=LEDGER)]
    assert first == second
    other = [t.signature() for t in tasks.generate_suite(14, seed=10, ledger_db=LEDGER)]
    assert first != other


def test_prompts_do_not_state_their_answers() -> None:
    """No expected number may appear in a prompt unless the prompt supplies it."""
    for seed in range(12):
        for family in tasks.FAMILIES:
            task = tasks.generate_task(family, seed * 104729 + 5, LEDGER)
            givens = {
                round(float(v), 9)
                for v in task.inputs.values()
                if isinstance(v, (int, float)) and not isinstance(v, bool)
            }
            for name, value in task.expected.items():
                if not isinstance(value, float) or isinstance(value, bool):
                    continue
                if round(value, 9) in givens:
                    continue
                for digits in (3, 4, 5):
                    assert f"{value:.{digits}f}" not in task.prompt, (
                        f"{task.task_id} leaks {name}"
                    )
