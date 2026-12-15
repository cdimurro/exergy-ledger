"""Shared numeric coercion used by companion and dynamic-T0 modules."""

from __future__ import annotations

import math


def finite_float(value: float, name: str) -> float:
    """Return value as a finite float, rejecting bools and non-numeric input."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be numeric, got {value!r}")
    val = float(value)
    if not math.isfinite(val):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return val
