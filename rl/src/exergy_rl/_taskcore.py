"""Shared task primitives for the Exergy Ledger verifiable-RL environment.

Kept separate from :mod:`exergy_rl.tasks` so additional task-family modules can
build tasks without importing the registry that imports them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Task:
    """One RL episode specification. ``expected`` and ``hidden`` never leak."""

    task_id: str
    family: str
    difficulty: int
    prompt: str
    image: str
    allowed_tools: tuple[str, ...]
    tool_budget: int
    answer_schema: dict[str, dict[str, Any]]
    expected: dict[str, Any]
    inputs: dict[str, Any] = field(default_factory=dict)
    hidden: dict[str, Any] = field(default_factory=dict)
    discipline: dict[str, Any] | None = None
    provenance_check: dict[str, Any] | None = None
    reference: dict[str, Any] = field(default_factory=dict)
    seed: int = 0

    def signature(self) -> str:
        """Stable identity from family plus public inputs, for deduplication."""
        parts = [self.family] + [f"{k}={self.inputs[k]}" for k in sorted(self.inputs)]
        return "|".join(parts)

    def observation(self) -> dict[str, Any]:
        """What the policy is allowed to see: prompt, tools, budget, schema."""
        return {
            "task_id": self.task_id,
            "prompt": self.prompt,
            "allowed_tools": list(self.allowed_tools),
            "tool_budget": self.tool_budget,
            "answer_fields": {
                name: spec["type"] for name, spec in self.answer_schema.items()
            },
        }


def num(tol: float = 1e-3, rtol: float = 0.0) -> dict[str, Any]:
    """Answer-schema entry for a numeric field with absolute and relative tolerance."""
    return {"type": "number", "tol": tol, "rtol": rtol}
