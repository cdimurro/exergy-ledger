"""Physical State Pack JSON-schema loading and V01-V18 validation."""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path
from typing import Any

from .models import LedgerRecord
from .quality import compute_quality
from .validation import validate_records
from .vocab import load_record_schema


def load_state_pack_schema(schema_path: Path | None = None) -> dict[str, Any]:
    """Load the v0.2 JSON Schema for community Physical State Packs."""
    if schema_path is not None:
        return json.loads(schema_path.read_text(encoding="utf-8"))
    packaged = resources.files("exergy_ledger").joinpath(
        "data/physical_state_pack_v0.2.schema.json"
    )
    if packaged.is_file():
        return json.loads(packaged.read_text(encoding="utf-8"))
    repo_root = Path(__file__).resolve().parents[2]
    candidate = repo_root / "schemas" / "physical_state_pack_v0.2.schema.json"
    if candidate.exists():
        return json.loads(candidate.read_text(encoding="utf-8"))
    raise FileNotFoundError(f"state pack JSON schema not found at {candidate}")


def validate_state_pack(
    pack_path: Path,
    *,
    pack_schema_path: Path | None = None,
    record_schema_path: Path | None = None,
) -> dict[str, Any]:
    """Validate a federated Physical State Pack JSON against schemas and V01-V18."""
    try:
        from jsonschema import Draft202012Validator
    except ImportError as exc:
        raise ImportError(
            "jsonschema is required for validate_state_pack; install exergy-ledger[dev]"
        ) from exc

    raw_pack = json.loads(pack_path.read_text(encoding="utf-8"))
    pack_schema = load_state_pack_schema(pack_schema_path)
    pack_validator = Draft202012Validator(pack_schema)
    schema_errors = [
        f"{'/'.join(str(p) for p in err.path) or '<root>'}: {err.message}"
        for err in sorted(
            pack_validator.iter_errors(raw_pack), key=lambda e: list(e.path)
        )
    ]

    if not isinstance(raw_pack, dict) or not isinstance(raw_pack.get("records"), list):
        return {
            "ok": False,
            "pack_id": raw_pack.get("pack_id") if isinstance(raw_pack, dict) else None,
            "record_count": 0,
            "schema_errors": schema_errors
            or ["pack must be an object with a 'records' array"],
            "record_schema_errors": [],
            "validation": None,
        }

    if raw_pack.get("redistributable") != "Y":
        schema_errors.append(
            "redistributable: public Physical State Packs must declare redistributable='Y'"
        )

    record_schema = load_record_schema(record_schema_path)
    rec_validator = Draft202012Validator(record_schema)

    computed_records: list[LedgerRecord] = []
    record_schema_errors: list[str] = []
    for idx, raw_rec in enumerate(raw_pack["records"]):
        try:
            rec = compute_quality(LedgerRecord.from_dict(raw_rec))
            computed_records.append(rec)
            for err in sorted(
                rec_validator.iter_errors(rec.to_dict()), key=lambda e: list(e.path)
            ):
                loc = "/".join(str(p) for p in err.path) or "<root>"
                record_schema_errors.append(f"records[{idx}].{loc}: {err.message}")
        except (TypeError, ValueError, KeyError) as exc:
            record_schema_errors.append(f"records[{idx}]: {exc}")

    _, report = validate_records(computed_records, release_mode=True)
    ok = not schema_errors and not record_schema_errors and report.ok

    return {
        "ok": ok,
        "pack_id": raw_pack.get("pack_id"),
        "contributor": raw_pack.get("contributor"),
        "license": raw_pack.get("license"),
        "record_count": len(computed_records),
        "schema_errors": schema_errors,
        "record_schema_errors": record_schema_errors,
        "validation": report.to_dict(),
    }
