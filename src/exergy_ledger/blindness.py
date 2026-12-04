"""Exergy Blindness Index (F0 Gap Leaderboard) & Physical State Pack validator."""

from __future__ import annotations

import json
from collections import defaultdict
from importlib import resources
from pathlib import Path
from typing import Any, Iterable

from .models import LedgerRecord
from .quality import compute_quality
from .validation import validate_records
from .vocab import load_record_schema


def _diagnose_missing_state(rec: LedgerRecord) -> tuple[list[str], str]:
    """Identify missing physical-state fields and recommended fidelity upgrade tier."""
    if rec.primary_equivalence_method == "substitution":
        return ["physical_energy_content_accounting"], "F1"
    if rec.stream_type == "heat":
        if rec.carrier == "steam":
            return ["source_c", "pressure_bar_abs", "phase"], "F2"
        target_tier = (
            "F2" if (rec.facility_id or rec.carrier == "district_heat") else "F1"
        )
        return [
            "source_c",
            "source_c_min",
            "source_c_max",
            "return_c",
            "sink_c",
        ], target_tier
    if rec.stream_type == "cooling":
        return ["cold_service_c", "ambient_sink_c"], "F2"
    if rec.stream_type == "fuel":
        if rec.carrier == "fuel_unspecified":
            target_tier = "F2" if rec.facility_id else "F1"
            return ["carrier", "energy_basis"], target_tier
        if rec.energy_basis not in {"HHV", "LHV"}:
            return ["energy_basis"], "F1"
        return ["chemical_exergy_reference_factor"], "F1"
    return ["physical_state_variables"], "F1"


def _group_key(rec: LedgerRecord, group_by: str) -> tuple[str, str, str, str]:
    if group_by == "geo_source_carrier":
        return (rec.geo_code, rec.sector_code, rec.carrier, rec.source_id)
    if group_by == "geo":
        return (rec.geo_code, "*", "*", "*")
    if group_by == "source":
        return ("*", "*", "*", rec.source_id)
    if group_by == "carrier":
        return ("*", "*", rec.carrier, "*")
    raise ValueError(
        f"unsupported group_by {group_by!r}; expected 'geo_source_carrier', 'geo', 'source', or 'carrier'"
    )


def _deduplicate_empirical_scope(
    records: Iterable[LedgerRecord],
) -> tuple[list[LedgerRecord], int, float]:
    """Filter empirical positive-energy records to a non-overlapping leaf scope.

    Prevents double-counting across:
    - Multiple stages of the same source (keeps one primary reporting stage per source:
      final > secondary > useful > primary).
    - Multiple reporting years for aggregate/national series (keeps latest year per
      source/geo/facility/stage; distinct facilities retain all audited records).
    - Aggregate geographies (EU27, USA) when sub-geographies exist in the same source,
      and eGRID subregions when ISO3166-2 states exist in the same source.
    - TOTAL sector rows when sub-sectors exist in the same (source, geo, stage, year).
    """
    empirical = [
        rec
        for rec in records
        if rec.data_quality_flag != "reference_calculation"
        and rec.energy_mwh is not None
        and rec.energy_mwh > 0.0
    ]
    raw_count = len(empirical)
    raw_energy_mwh = sum(rec.energy_mwh or 0.0 for rec in empirical)

    stage_prio = {"final": 0, "secondary": 1, "useful": 2, "primary": 3}
    by_src_stages: dict[str, set[str]] = defaultdict(set)
    by_src_schemes: dict[str, set[str]] = defaultdict(set)
    by_src_geos: dict[str, set[str]] = defaultdict(set)
    has_subsectors: set[tuple[str, str, str, str]] = set()
    latest_year: dict[tuple[str, str, str, str], str] = {}

    for rec in empirical:
        yr = (rec.period_start or "")[:4]
        by_src_stages[rec.source_id].add(rec.stage)
        if rec.geo_scheme:
            by_src_schemes[rec.source_id].add(rec.geo_scheme)
        by_src_geos[rec.source_id].add(rec.geo_code)
        if rec.sector_code != "TOTAL":
            has_subsectors.add((rec.source_id, rec.geo_code, rec.stage, yr))
        yk = (rec.source_id, rec.geo_code, rec.facility_id or "", rec.stage)
        if yk not in latest_year or yr > latest_year[yk]:
            latest_year[yk] = yr

    chosen_stage = {
        sid: min(stgs, key=lambda s: stage_prio.get(s, 9))
        for sid, stgs in by_src_stages.items()
    }

    scoped: list[LedgerRecord] = []
    for rec in empirical:
        if rec.stage != chosen_stage[rec.source_id]:
            continue
        yr = (rec.period_start or "")[:4]
        yk = (rec.source_id, rec.geo_code, rec.facility_id or "", rec.stage)
        if yr != latest_year[yk]:
            continue
        sub_geos = by_src_geos[rec.source_id] - {"EU27", "USA"}
        if rec.geo_code in {"EU27", "USA"} and sub_geos:
            continue
        if rec.geo_scheme == "eGRID" and "ISO3166-2" in by_src_schemes[rec.source_id]:
            continue
        if (
            rec.sector_code == "TOTAL"
            and (rec.source_id, rec.geo_code, rec.stage, yr) in has_subsectors
        ):
            continue
        scoped.append(rec)

    return scoped, raw_count, raw_energy_mwh


def compute_blindness_index(
    records: Iterable[LedgerRecord],
    *,
    group_by: str = "geo_source_carrier",
    deduplicate: bool = True,
) -> dict[str, Any]:
    """Compute the Exergy Blindness Index (F0 share) and ranked state-bounty board."""
    if deduplicate:
        scoped, raw_count, raw_energy_mwh = _deduplicate_empirical_scope(records)
    else:
        scoped = [
            rec
            for rec in records
            if rec.data_quality_flag != "reference_calculation"
            and rec.energy_mwh is not None
            and rec.energy_mwh > 0.0
        ]
        raw_count = len(scoped)
        raw_energy_mwh = sum(rec.energy_mwh or 0.0 for rec in scoped)

    total_empirical_records = 0
    blind_record_count = 0
    total_empirical_energy_mwh = 0.0
    blind_energy_mwh = 0.0

    source_totals: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "total_records": 0,
            "f0_record_count": 0,
            "total_energy_mwh": 0.0,
            "f0_blind_energy_mwh": 0.0,
            "stages": set(),
            "missing_fields": set(),
        }
    )
    buckets: dict[tuple[str, str, str, str], dict[str, Any]] = defaultdict(
        lambda: {
            "record_count": 0,
            "blind_energy_mwh": 0.0,
            "missing_fields": set(),
            "upgrade_tiers": set(),
            "sample_record_ids": [],
        }
    )

    for rec in scoped:
        assert rec.energy_mwh is not None
        total_empirical_records += 1
        total_empirical_energy_mwh += rec.energy_mwh
        src_bucket = source_totals[rec.source_id]
        src_bucket["total_records"] += 1
        src_bucket["total_energy_mwh"] += rec.energy_mwh
        src_bucket["stages"].add(rec.stage)

        if rec.fidelity_tier != "F0":
            continue

        blind_record_count += 1
        blind_energy_mwh += rec.energy_mwh
        missing, upgrade = _diagnose_missing_state(rec)
        src_bucket["f0_record_count"] += 1
        src_bucket["f0_blind_energy_mwh"] += rec.energy_mwh
        src_bucket["missing_fields"].update(missing)

        key = _group_key(rec, group_by)
        bucket = buckets[key]
        bucket["record_count"] += 1
        bucket["blind_energy_mwh"] += rec.energy_mwh
        bucket["missing_fields"].update(missing)
        bucket["upgrade_tiers"].add(upgrade)
        if len(bucket["sample_record_ids"]) < 5:
            bucket["sample_record_ids"].append(rec.record_id)

    blind_share_pct = (
        round(100.0 * blind_energy_mwh / total_empirical_energy_mwh, 4)
        if total_empirical_energy_mwh > 0.0
        else 0.0
    )

    by_source: list[dict[str, Any]] = []
    for sid, sdata in sorted(
        source_totals.items(),
        key=lambda kv: (
            -kv[1]["f0_blind_energy_mwh"],
            -kv[1]["total_energy_mwh"],
            kv[0],
        ),
    ):
        tot_e = sdata["total_energy_mwh"]
        f0_e = sdata["f0_blind_energy_mwh"]
        by_source.append(
            {
                "source_id": sid,
                "stages": sorted(sdata["stages"]),
                "total_records": sdata["total_records"],
                "f0_record_count": sdata["f0_record_count"],
                "total_energy_mwh": round(tot_e, 3),
                "f0_blind_energy_mwh": round(f0_e, 3),
                "f0_share_pct": round(100.0 * f0_e / tot_e, 4) if tot_e > 0.0 else 0.0,
                "missing_state_fields": sorted(sdata["missing_fields"]),
            }
        )

    ranked_items = sorted(
        buckets.items(),
        key=lambda kv: (-kv[1]["blind_energy_mwh"], kv[0]),
    )

    bounty_board: list[dict[str, Any]] = []
    for rank, (key, data) in enumerate(ranked_items, start=1):
        geo_code, sector_code, carrier, source_id = key
        share_pct = (
            round(100.0 * data["blind_energy_mwh"] / total_empirical_energy_mwh, 4)
            if total_empirical_energy_mwh > 0.0
            else 0.0
        )
        upgrade_tier = "F2" if "F2" in data["upgrade_tiers"] else "F1"
        bounty_board.append(
            {
                "rank": rank,
                "geo_code": geo_code,
                "sector_code": sector_code,
                "carrier": carrier,
                "source_id": source_id,
                "record_count": data["record_count"],
                "blind_energy_mwh": round(data["blind_energy_mwh"], 3),
                "blind_share_of_total_pct": share_pct,
                "missing_state_fields": sorted(data["missing_fields"]),
                "recommended_upgrade_tier": upgrade_tier,
                "sample_record_ids": data["sample_record_ids"],
            }
        )

    return {
        "group_by": group_by,
        "scope": "deduplicated_leaf_latest_year" if deduplicate else "all_rows",
        "raw_empirical_records": raw_count,
        "raw_empirical_energy_mwh": round(raw_energy_mwh, 3),
        "total_empirical_records": total_empirical_records,
        "blind_record_count": blind_record_count,
        "total_empirical_energy_mwh": round(total_empirical_energy_mwh, 3),
        "blind_energy_mwh": round(blind_energy_mwh, 3),
        "blind_share_pct": blind_share_pct,
        "by_source": by_source,
        "bounty_count": len(bounty_board),
        "bounty_board": bounty_board,
    }


def render_blindness_markdown(index_payload: dict[str, Any], *, top_n: int = 20) -> str:
    """Render a concise Markdown Exergy Blindness Index & Missing-State Bounty Board."""
    total_twh = index_payload["total_empirical_energy_mwh"] / 1e6
    blind_twh = index_payload["blind_energy_mwh"] / 1e6
    lines = [
        "# Exergy Blindness Index (F0 Missing-State Share)",
        "",
        "Verified Layer 1-3 empirical share of reported energy lacking temperature or carrier-state metadata (`fidelity_tier = F0`).",
        f"Scope: `{index_payload.get('scope', 'deduplicated_leaf_latest_year')}` (excludes aggregate EU27/USA/TOTAL overlaps, multi-stage double counting, and multi-year duplicate national balances; {index_payload.get('raw_empirical_records', index_payload['total_empirical_records']):,} raw empirical rows in DB).",
        "",
        f"- **Deduplicated empirical records**: {index_payload['total_empirical_records']:,}",
        f"- **F0 blind records**: {index_payload['blind_record_count']:,}",
        f"- **Deduplicated empirical energy**: {total_twh:,.2f} TWh",
        f"- **F0 blind energy**: {blind_twh:,.2f} TWh ({index_payload['blind_share_pct']:.2f}%)",
        "",
        "## Per-Source Exergy Blindness Breakdown",
        "",
        "| Source ID | Stage | Records | F0 Records | Total Energy (TWh) | F0 Blind Energy (TWh) | F0 Share (%) | Missing State Fields |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for s in index_payload.get("by_source", []):
        missing = ", ".join(s["missing_state_fields"]) or "none (F1+)"
        stg = ",".join(s.get("stages") or []) or "-"
        lines.append(
            f"| `{s['source_id']}` | `{stg}` | {s['total_records']:,} | {s['f0_record_count']:,} | "
            f"{s['total_energy_mwh'] / 1e6:,.2f} | {s['f0_blind_energy_mwh'] / 1e6:,.2f} | "
            f"{s['f0_share_pct']:.2f}% | {missing} |"
        )
    lines.extend(
        [
            "",
            f"## Top {min(top_n, len(index_payload['bounty_board']))} Missing-State Bounties",
            "",
            "| Rank | Geo | Sector | Carrier | Source | Blind Energy (TWh) | Missing State Fields | Target |",
            "|---:|---|---|---|---|---:|---|---|",
        ]
    )
    for item in index_payload["bounty_board"][:top_n]:
        missing_str = ", ".join(item["missing_state_fields"])
        lines.append(
            f"| {item['rank']} | {item['geo_code']} | {item['sector_code']} | "
            f"{item['carrier']} | {item['source_id']} | "
            f"{item['blind_energy_mwh'] / 1e6:,.3f} | {missing_str} | "
            f"{item['recommended_upgrade_tier']} |"
        )
    return "\n".join(lines) + "\n"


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
