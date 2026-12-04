"""Packaged controlled vocabularies, source registry, and JSON schema loaders."""

from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any


@lru_cache(maxsize=1)
def load_vocab() -> dict[str, Any]:
    """Load packaged controlled vocabularies and crosswalks."""
    path = resources.files("exergy_ledger").joinpath("data/vocab.json")
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_sources() -> list[dict[str, Any]]:
    """Load the verified source registry."""
    path = resources.files("exergy_ledger").joinpath("data/sources.json")
    return json.loads(path.read_text(encoding="utf-8"))


def source_index() -> dict[str, dict[str, Any]]:
    """Return source metadata indexed by source_id."""
    return {entry["source_id"]: entry for entry in load_sources()}


def load_record_schema(schema_path: Path | None = None) -> dict[str, Any]:
    """Load the v0.2 JSON Schema for ledger records."""
    if schema_path is not None:
        return json.loads(schema_path.read_text(encoding="utf-8"))
    packaged = resources.files("exergy_ledger").joinpath(
        "data/exergy_ledger_record_v0.2.schema.json"
    )
    if packaged.is_file():
        return json.loads(packaged.read_text(encoding="utf-8"))
    repo_root = Path(__file__).resolve().parents[2]
    candidate = repo_root / "schemas" / "exergy_ledger_record_v0.2.schema.json"
    if candidate.exists():
        return json.loads(candidate.read_text(encoding="utf-8"))
    raise FileNotFoundError(f"record JSON schema not found at {candidate}")
