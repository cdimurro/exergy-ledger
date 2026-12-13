"""Sandboxed tool environment for Exergy Ledger RL episodes.

The same tool semantics are served to every coding harness: in-process for the
local runner and tests, over MCP or a thin CLI inside a container. Tools are
typed and structured on purpose. A free-text "ask the plant engineer" tool would
turn every episode into an open-ended natural-language parse, so an episode can
only ask for a named telemetry slot, and only the slots the task declares.

Two images are supported. ``sci-thin`` has Python with the scientific stack but
no Exergy Ledger package, so physics tasks measure the model's own reasoning.
``sci-full`` adds the ledger CLI, its SQLite database, and the resolver, so
analyst tasks measure tool use and provenance instead.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from .tasks import SLOTS, Task

MAX_ROWS = 200


@dataclass
class Trace:
    """The tool calls and answer of one episode."""

    calls: list[dict[str, Any]] = field(default_factory=list)
    answer: dict[str, Any] | None = None


class ToolError(Exception):
    """A tool rejected its arguments."""


class Sandbox:
    """Per-episode tool surface with budget and allow-list enforcement."""

    def __init__(
        self,
        task: Task,
        *,
        root: Path | None = None,
        ledger_db: Path | None = None,
    ) -> None:
        self.task = task
        self.root = Path(root) if root is not None else None
        self.ledger_db = Path(ledger_db) if ledger_db else None
        self.trace = Trace()
        self._handlers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
            "write_answer": self._write_answer,
            "ask_site_engineer": self._ask_site_engineer,
            "query_ledger": self._query_ledger,
            "resolve_temperature_state": self._resolve,
            "compute_exergy": self._compute_exergy,
        }

    # -- dispatch ---------------------------------------------------------
    def call(self, name: str, args: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Invoke a tool, recording the call whether it succeeds or fails."""
        args = dict(args or {})
        record: dict[str, Any] = {"tool": name, "args": args, "ok": False}
        self.trace.calls.append(record)
        if name not in self.task.allowed_tools:
            record["error"] = f"tool {name!r} is not available for this task"
            return {"ok": False, "error": record["error"]}
        handler = self._handlers.get(name)
        if handler is None:
            record["error"] = f"unknown tool {name!r}"
            return {"ok": False, "error": record["error"]}
        try:
            result = handler(args)
        except (ToolError, ValueError, KeyError) as exc:
            record["error"] = str(exc)
            return {"ok": False, "error": str(exc)}
        record["ok"] = True
        record["result_bytes"] = len(json.dumps(result, default=str))
        return result

    # -- tools ------------------------------------------------------------
    def _write_answer(self, args: dict[str, Any]) -> dict[str, Any]:
        payload = args.get("payload")
        if not isinstance(payload, dict):
            raise ToolError("write_answer requires a 'payload' object")
        errors = []
        for name, spec in self.task.answer_schema.items():
            if name not in payload:
                errors.append(f"missing field {name!r} (expected {spec['type']})")
                continue
            if not _type_ok(spec["type"], payload[name]):
                errors.append(f"field {name!r} must be {spec['type']}")
        self.trace.answer = dict(payload)
        if self.root is not None:
            target = Path(self.root) / "work"
            target.mkdir(parents=True, exist_ok=True)
            (target / "answer.json").write_text(
                json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
            )
        return {"ok": not errors, "field_errors": errors}

    def _ask_site_engineer(self, args: dict[str, Any]) -> dict[str, Any]:
        slot = args.get("slot")
        if slot not in SLOTS:
            raise ToolError(f"slot must be one of {list(SLOTS)}, got {slot!r}")
        remaining = self.task.tool_budget - self._answered_calls()
        if remaining <= 0:
            raise ToolError("telemetry request budget exhausted")
        if slot not in self.task.hidden:
            return {"ok": True, "slot": slot, "status": "not_published"}
        return {
            "ok": True,
            "slot": slot,
            "status": "published",
            "value": self.task.hidden[slot],
        }

    def _answered_calls(self) -> int:
        return sum(
            1
            for c in self.trace.calls
            if c["tool"] == "ask_site_engineer" and c.get("ok")
        )

    def _query_ledger(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.ledger_db is None or not self.ledger_db.is_file():
            raise ToolError("ledger database is not available in this image")
        sql = str(args.get("sql", "")).strip().rstrip(";")
        head = sql.lstrip("( \n\t").lower()
        if not (head.startswith("select") or head.startswith("with")):
            raise ToolError("only SELECT or WITH queries are permitted")
        con = sqlite3.connect(f"file:{self.ledger_db}?mode=ro", uri=True)
        try:
            cur = con.execute(sql)
            columns = [d[0] for d in cur.description or []]
            rows = cur.fetchmany(MAX_ROWS)
        except sqlite3.Error as exc:
            raise ToolError(f"sql error: {exc}") from exc
        finally:
            con.close()
        return {
            "ok": True,
            "columns": columns,
            "rows": [list(r) for r in rows],
            "truncated": len(rows) >= MAX_ROWS,
        }

    def _resolve(self, args: dict[str, Any]) -> dict[str, Any]:
        from exergy_ledger.resolver import resolve_temperature_state

        allowed = {
            k: args[k]
            for k in (
                "energy_mwh",
                "carrier",
                "sink_c",
                "source_c",
                "return_c",
                "cold_service_c",
                "ambient_sink_c",
                "setpoint_c",
                "pressure_bar_abs",
                "pressure_bar_gauge",
                "pressure_psi_g",
                "nameplate_supply_c",
                "nameplate_return_c",
                "nameplate_pressure_bar_g",
                "nameplate_pressure_bar_abs",
                "process_key",
            )
            if k in args
        }
        return resolve_temperature_state(**allowed)

    def _compute_exergy(self, args: dict[str, Any]) -> dict[str, Any]:
        from exergy_ledger.models import LedgerRecord
        from exergy_ledger.quality import compute_quality

        record = LedgerRecord(
            record_id="RL-PROBE",
            chain_id="RL-PROBE",
            stage=str(args.get("stage", "useful")),
            stream_type=str(args.get("stream_type", "heat")),
            carrier=str(args.get("carrier", "heat_unspecified")),
            energy_value=args.get("energy_value"),
            energy_unit=args.get("energy_unit", "MWh_th"),
            energy_basis=str(args.get("energy_basis", "NA")),
            source_c=args.get("source_c"),
            source_c_min=args.get("source_c_min"),
            source_c_max=args.get("source_c_max"),
            return_c=args.get("return_c"),
            sink_c=args.get("sink_c"),
            cold_service_c=args.get("cold_service_c"),
            ambient_sink_c=args.get("ambient_sink_c"),
            pressure_bar_abs=args.get("pressure_bar_abs"),
            primary_equivalence_method=args.get("primary_equivalence_method"),
            accessible_exergy_mwh=args.get("accessible_exergy_mwh"),
            exergy_method_id=str(
                args.get("exergy_method_id", "thermal.carnot.constant_temperature.v1")
            ),
        )
        out = compute_quality(record)
        return {
            "fx": out.fx,
            "fx_low": out.fx_low,
            "fx_high": out.fx_high,
            "fx_high_open": out.fx_high_open,
            "accessible_exergy_mwh": out.accessible_exergy_mwh,
            "accessible_exergy_mwh_low": out.accessible_exergy_mwh_low,
            "energy_mwh": out.energy_mwh,
            "fidelity_tier": out.fidelity_tier,
            "exergy_method_id": out.exergy_method_id,
            "notation": out.notation,
        }


def _type_ok(kind: str, value: Any) -> bool:
    if kind == "null":
        return value is None
    if kind == "number_or_null":
        return value is None or (
            isinstance(value, (int, float)) and not isinstance(value, bool)
        )
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "bool":
        return isinstance(value, bool)
    if kind == "str":
        return isinstance(value, str)
    if kind == "list_int":
        return isinstance(value, list) and all(
            isinstance(v, int) and not isinstance(v, bool) for v in value
        )
    return False


@dataclass
class EpisodeResult:
    """Outcome of one simulated episode."""

    task: Task
    trace: Trace
    turns: int
    transcript: list[dict[str, Any]] = field(default_factory=list)


def run_episode(
    task: Task,
    policy: Callable[[dict[str, Any], Sandbox], Mapping[str, Any]],
    *,
    root: Path | None = None,
    ledger_db: Path | None = None,
    max_turns: int | None = None,
) -> EpisodeResult:
    """Drive one task with ``policy`` until it answers or runs out of turns.

    ``policy`` receives the observation and the sandbox, and returns either
    ``{"tool": name, "args": {...}}`` or ``{"answer": {...}}``. The runner does
    not decide what is correct; :func:`exergy_rl.verifier.grade` does.
    """
    sandbox = Sandbox(task, root=root, ledger_db=ledger_db)
    # Allow enough turns to observe a budget violation; the violation itself is
    # what zeroes the reward, so the ceiling must not hide it.
    turns_cap = max_turns if max_turns is not None else 3 * task.tool_budget + 2
    transcript: list[dict[str, Any]] = []
    observation = task.observation()
    for turn in range(1, turns_cap + 1):
        action = policy(observation, sandbox)
        if "answer" in action:
            sandbox.call("write_answer", {"payload": dict(action["answer"])})
            transcript.append({"turn": turn, "answer": action["answer"]})
            return EpisodeResult(task, sandbox.trace, turn, transcript)
        name = str(action.get("tool", ""))
        result = sandbox.call(name, action.get("args") or {})
        transcript.append({"turn": turn, "tool": name, "result": result})
        observation = task.observation()
    return EpisodeResult(task, sandbox.trace, turns_cap, transcript)
