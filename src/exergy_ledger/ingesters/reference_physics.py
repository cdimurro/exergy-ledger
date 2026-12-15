"""SRC-REF-PHYSICS: Exact deterministic physical reference chains (not up for interpretation)."""

from __future__ import annotations

from ..models import LedgerRecord
from ._reference_cooling import _rows as _cooling_rows
from ._reference_heat import _rows as _heat_rows

__all__ = ["build_reference_physics_records"]


def build_reference_physics_records() -> list[LedgerRecord]:
    """Generate exact, deterministic thermodynamic reference chains."""
    return [*_heat_rows(), *_cooling_rows()]
