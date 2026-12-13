"""Verifiable-RL environment for the Exergy Ledger training program.

Public surface:

* :mod:`exergy_rl.oracle` -- independent physics oracle (no ``exergy_ledger`` import)
* :mod:`exergy_rl.tasks` -- seeded, non-leaking task generators
* :mod:`exergy_rl.verifier` -- deterministic reward
* :mod:`exergy_rl.env` -- sandboxed tool surface and episode runner
* :mod:`exergy_rl.policies` -- reward fixtures, not training data
"""

from __future__ import annotations

from .env import Sandbox, Trace, run_episode
from .tasks import FAMILIES, Task, generate_suite, generate_task
from .verifier import Grade, grade

__all__ = [
    "FAMILIES",
    "Grade",
    "Sandbox",
    "Task",
    "Trace",
    "generate_suite",
    "generate_task",
    "grade",
    "run_episode",
]
