"""Keep published record IDs stable across dataset rebuilds.

Ingesters number rows in source order, so a removed or added upstream row would
shift every later ID. The registry pins each row's natural key to the ID it was
first published under. Removed rows stay registered so their IDs are never reused.
Before releasing a new dataset, run add_published_ids(<sqlite>) on the release
build and commit the registry, or the next rebuild can renumber the new rows.
"""

from __future__ import annotations

import gzip
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path

from .models import LedgerRecord

REGISTRY_PATH = Path(__file__).resolve().parent / "data" / "record_ids.tsv.gz"

RecordKey = tuple[str, str, str, str]  # source_id, chain_id, stream_id, stage


def load_registry(path: Path = REGISTRY_PATH) -> dict[RecordKey, str]:
    """Read the natural-key to record_id registry."""
    registry: dict[RecordKey, str] = {}
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            source_id, chain_id, stream_id, stage, record_id = line.rstrip("\n").split(
                "\t"
            )
            registry[(source_id, chain_id, stream_id, stage)] = record_id
    return registry


def add_published_ids(sqlite_path: Path, path: Path = REGISTRY_PATH) -> int:
    """Register the rows of a published database; existing entries never change."""
    registry = load_registry(path) if path.exists() else {}
    before = len(registry)
    with closing(sqlite3.connect(Path(sqlite_path))) as conn:
        rows = conn.execute(
            "SELECT source_id, chain_id, COALESCE(stream_id, ''), stage, record_id "
            "FROM records"
        ).fetchall()
    for source_id, chain_id, stream_id, stage, record_id in rows:
        registry.setdefault((source_id, chain_id, stream_id, stage), record_id)
    body = "".join(
        "\t".join((*key, record_id)) + "\n"
        for key, record_id in sorted(registry.items(), key=lambda item: item[1])
    )
    path.write_bytes(gzip.compress(body.encode("utf-8"), mtime=0))
    return len(registry) - before


def apply_stable_record_ids(
    records: Iterable[LedgerRecord], registry: dict[RecordKey, str] | None = None
) -> None:
    """Give known rows their published ID and new rows an unused higher number."""
    registry = load_registry() if registry is None else registry
    highest: dict[str, int] = {}
    for record_id in registry.values():
        prefix, _, number = record_id.rpartition("-")
        if number.isdigit():
            highest[prefix] = max(highest.get(prefix, 0), int(number))

    used: set[str] = set()
    unregistered: list[LedgerRecord] = []
    for rec in records:
        key = (rec.source_id, rec.chain_id, rec.stream_id or "", rec.stage)
        record_id = registry.get(key)
        if record_id and record_id not in used:
            rec.record_id = record_id
            used.add(record_id)
        else:
            unregistered.append(rec)

    for rec in unregistered:
        prefix, _, number = rec.record_id.rpartition("-")
        if prefix in highest and number.isdigit():
            highest[prefix] += 1
            rec.record_id = f"{prefix}-{highest[prefix]:0{len(number)}d}"
