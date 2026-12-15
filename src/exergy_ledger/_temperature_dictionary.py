"""Cited Temperature Dictionary loading and structured lookup."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any


@lru_cache(maxsize=1)
def _load_dictionary_raw() -> dict[str, Any]:
    path = Path(__file__).resolve().parent / "data" / "temperature_dictionary.json"
    return json.loads(path.read_text(encoding="utf-8"))


def load_temperature_dictionary() -> list[dict[str, Any]]:
    """Return all cited entries from the packaged Temperature Dictionary."""
    return list(_load_dictionary_raw()["entries"])


def lookup_temperature_dictionary(
    *,
    process_key: str | None = None,
    end_use: str | None = None,
    sector_code: str | None = None,
    carrier: str | None = None,
) -> dict[str, Any] | None:
    """Match a structured process key, alias, end_use, or sector against the dictionary."""
    entries = load_temperature_dictionary()
    if process_key:
        q = process_key.strip().lower().replace("-", "_").replace(" ", "_")
        for entry in entries:
            if entry["process_id"] == q or q in [
                a.lower() for a in entry.get("aliases", [])
            ]:
                return entry
        for entry in entries:
            if q in entry["label"].lower() or any(
                q in a.lower() for a in entry.get("aliases", [])
            ):
                return entry

    best: tuple[int, dict[str, Any]] | None = None
    for entry in entries:
        score = 0
        if sector_code and sector_code in entry.get("sector_codes", []):
            score += 4
        if end_use and end_use in entry.get("end_uses", []):
            score += 3
        if (
            carrier
            and carrier != "heat_unspecified"
            and carrier in entry.get("carriers", [])
        ):
            score += 2
        if score >= 5 and (best is None or score > best[0]):
            best = (score, entry)
    if best is not None:
        return best[1]
    if end_use in {"space_heating", "water_heating", "cooling_refrigeration"}:
        for entry in entries:
            if end_use in entry.get("end_uses", []):
                return entry
    return None
