"""Command line entry points for the Exergy Ledger RL program.

    python -m exergy_rl.cli dataset --count 200 --out build/rl/tasks_dev.jsonl
    python -m exergy_rl.cli episode --family missing_state --seed 7
    python -m exergy_rl.cli eval --count 6 --json

The dataset command writes only public task fields: expected values and hidden
telemetry never leave the verifier.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import env, policies, tasks, verifier

DEFAULT_DB = Path("data/published/exergy_ledger.sqlite")


def _public(task: tasks.Task) -> dict[str, Any]:
    return {
        "task_id": task.task_id,
        "family": task.family,
        "difficulty": task.difficulty,
        "prompt": task.prompt,
        "image": task.image,
        "allowed_tools": list(task.allowed_tools),
        "tool_budget": task.tool_budget,
        "answer_fields": {
            name: spec["type"] for name, spec in task.answer_schema.items()
        },
    }


def _run(task: tasks.Task, fixture: str, db: Path | None) -> dict[str, Any]:
    result = env.run_episode(task, policies.FIXTURES[fixture](task), ledger_db=db)
    grade = verifier.grade(task, result.trace.answer, result.trace, ledger_db=db)
    return {
        "task_id": task.task_id,
        "family": task.family,
        "fixture": fixture,
        "turns": result.turns,
        "calls": len(result.trace.calls),
        **grade.to_dict(),
    }


def cmd_dataset(args: argparse.Namespace) -> int:
    suite = tasks.generate_suite(args.count, args.seed, ledger_db=args.db)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as handle:
        for task in suite:
            handle.write(json.dumps(_public(task), sort_keys=True) + "\n")
    print(f"wrote {len(suite)} tasks to {out}")
    return 0


def cmd_episode(args: argparse.Namespace) -> int:
    task = tasks.generate_task(args.family, args.seed, args.db)
    payload = _run(task, args.fixture, args.db)
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    suite = tasks.generate_suite(args.count, args.seed, ledger_db=args.db)
    rows = []
    for fixture in policies.FIXTURES:
        for task in suite:
            rows.append(_run(task, fixture, args.db))
    if args.json:
        print(json.dumps(rows, indent=2, sort_keys=True))
        return 0
    families = sorted({task.family for task in suite})
    header = "fixture".ljust(15) + "".join(f[:10].rjust(11) for f in families)
    print(header + "mean".rjust(8) + "zeroed".rjust(8))
    for fixture in policies.FIXTURES:
        subset = [r for r in rows if r["fixture"] == fixture]
        by_family: dict[str, list[float]] = {}
        for row in subset:
            by_family.setdefault(row["family"], []).append(row["score"])
        line = fixture.ljust(15)
        for family in families:
            scores = by_family.get(family, [])
            line += f"{(sum(scores) / len(scores)) if scores else 0.0:>11.3f}"
        mean = sum(r["score"] for r in subset) / len(subset)
        zeroed = sum(1 for r in subset if r["violations"])
        print(line + f"{mean:>8.3f}{zeroed:>8}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="exergy_rl", description=__doc__)
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB if DEFAULT_DB.is_file() else None,
        help="published ledger SQLite database",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    ds = sub.add_parser("dataset", help="write public task specifications as JSONL")
    ds.add_argument("--count", type=int, default=100)
    ds.add_argument("--seed", type=int, default=0)
    ds.add_argument("--out", default="build/rl/tasks_dev.jsonl")
    ds.set_defaults(func=cmd_dataset)

    ep = sub.add_parser("episode", help="run one task with a reward fixture")
    ep.add_argument("--family", default="thermal_point", choices=list(tasks.FAMILIES))
    ep.add_argument("--seed", type=int, default=0)
    ep.add_argument("--fixture", default="gold", choices=list(policies.FIXTURES))
    ep.set_defaults(func=cmd_episode)

    ev = sub.add_parser("eval", help="score every fixture across a suite")
    ev.add_argument("--count", type=int, default=6)
    ev.add_argument("--seed", type=int, default=0)
    ev.add_argument("--json", action="store_true")
    ev.set_defaults(func=cmd_eval)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
