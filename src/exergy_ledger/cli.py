"""Command-line interface for Exergy Ledger (build, validate, recompute, query, MCP)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .chains import build_chain_views
from .constants import CANONICAL_T0_C, SPEC_VERSION
from .excel_export import export_excel_v02
from .ingesters import (
    ingest_energy_institute_csv,
    ingest_heapo_csv,
    ingest_iea_balances_csv,
    ingest_nrel_thermal_csv,
    ingest_xai4heat_csv,
)
from .models import LedgerRecord
from .notation import parse_ledger_notation, verify_ledger_notation
from .pipeline import PipelineConfig, run_build
from .recompute import recompute_records_t0
from .storage import (
    query_sqlite,
    read_csv,
    read_jsonl,
    read_parquet,
    read_sqlite_records,
    write_csv,
    write_jsonl,
    write_parquet,
    write_sqlite,
)
from .validation import validate_records
from .vocab import load_record_schema, load_sources


def _load_records(path: Path) -> list[LedgerRecord]:
    suf = path.suffix.lower()
    if suf in {".sqlite", ".db"}:
        return read_sqlite_records(path)
    if suf == ".parquet":
        return read_parquet(path)
    if suf == ".csv":
        return read_csv(path)
    if suf == ".jsonl":
        return read_jsonl(path)
    raise ValueError(f"unsupported ledger input extension {suf!r}")


def _save_records(records: list[LedgerRecord], path: Path) -> Path:
    suf = path.suffix.lower()
    if suf in {".sqlite", ".db"}:
        return write_sqlite(records, load_sources(), path)
    if suf == ".parquet":
        return write_parquet(records, path)
    if suf == ".csv":
        return write_csv(records, path)
    if suf == ".jsonl":
        return write_jsonl(records, path)
    raise ValueError(f"unsupported ledger output extension {suf!r}")


def _cmd_build(args: argparse.Namespace) -> int:
    years = None
    if args.years and args.years.lower() != "all":
        years = tuple(int(y.strip()) for y in args.years.split(",") if y.strip())
    cfg = PipelineConfig(
        raw_dir=Path(args.raw_dir),
        output_dir=Path(args.output_dir),
        sink_c=args.sink_c,
        ember_years=years,
        include_ember_regions=args.include_regions,
        include_reference_physics=not args.no_reference_physics,
        xai4heat_csv=Path(args.xai4heat_csv) if args.xai4heat_csv else None,
        heapo_csv=Path(args.heapo_csv) if args.heapo_csv else None,
        nrel_thermal_csv=Path(args.nrel_thermal_csv) if args.nrel_thermal_csv else None,
        export_excel=not args.no_excel,
        export_reports=not args.no_reports,
        web_dir=Path(args.web_dir) if args.web_dir else None,
        strict_release_gate=not args.allow_non_public,
        download_missing=args.download_missing,
    )
    res = run_build(cfg)
    if args.json:
        print(json.dumps(res.to_dict(), indent=2))
    else:
        print(
            f"Built Exergy Ledger v{SPEC_VERSION} at T0={res.sink_c} C: "
            f"{res.records_published} published records, {res.chains_count} chains"
        )
        for sid, cnt in res.sources_ingested.items():
            print(f"  - {sid}: {cnt}")
        print(
            f"Validation: pass={res.validation_report.passed} "
            f"warn={res.validation_report.warned} fail={res.validation_report.failed}"
        )
        for name, path in res.artifacts.items():
            print(f"  [{name}] {path}")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    records = _load_records(Path(args.input))
    _, report = validate_records(
        records, release_mode=args.release_mode, annotate=False
    )
    schema_errors: list[str] = []
    if args.json_schema:
        import jsonschema

        schema = load_record_schema()
        validator = jsonschema.Draft202012Validator(schema)
        for rec in records:
            for err in validator.iter_errors(rec.to_dict()):
                schema_errors.append(f"{rec.record_id}: {err.message}")
                if len(schema_errors) >= 25:
                    break
            if len(schema_errors) >= 25:
                break

    payload = report.to_dict()
    if args.json_schema:
        payload["json_schema_error_count"] = len(schema_errors)
        payload["json_schema_errors"] = schema_errors
        payload["ok"] = payload["ok"] and not schema_errors

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(
            f"Validated {report.total_records} records: "
            f"pass={report.passed}, warn={report.warned}, fail={report.failed}"
        )
        for iss in report.issues[:20]:
            print(
                f"  [{iss.severity.upper()}] {iss.rule_id} ({iss.record_id or iss.chain_id}): {iss.message}"
            )
        for err in schema_errors[:10]:
            print(f"  [SCHEMA] {err}")
    return 0 if payload["ok"] else 1


def _cmd_recompute(args: argparse.Namespace) -> int:
    records = _load_records(Path(args.input))
    geo_map = None
    if args.geo_sink_map:
        geo_map = {
            k: float(v)
            for k, v in json.loads(
                Path(args.geo_sink_map).read_text(encoding="utf-8")
            ).items()
        }
    recomputed = recompute_records_t0(
        records,
        sink_c=args.sink_c,
        geo_sink_map=geo_map,
        update_cooling_ambient=args.update_cooling_ambient,
    )
    validated, report = validate_records(recomputed, release_mode=False, annotate=True)
    out_path = _save_records(validated, Path(args.output))
    out_info = {
        "ok": report.ok,
        "output": str(out_path),
        "records": len(validated),
        "sink_c": args.sink_c,
        "geo_sink_map_entries": len(geo_map) if geo_map else 0,
        "validation": {
            "passed": report.passed,
            "warned": report.warned,
            "failed": report.failed,
        },
    }
    if args.json:
        print(json.dumps(out_info, indent=2))
    else:
        print(
            f"Recomputed {len(validated)} records -> {out_path} (pass={report.passed}, fail={report.failed})"
        )
    return 0 if report.ok else 1


def _cmd_query(args: argparse.Namespace) -> int:
    rows = query_sqlite(
        Path(args.db),
        geo_code=args.geo,
        sector_code=args.sector,
        stage=args.stage,
        carrier=args.carrier,
        source_id=args.source,
        evidence_class=args.evidence_class,
        fidelity_tier=args.fidelity_tier,
        stream_type=args.stream_type,
        year=args.year,
        scope=args.scope,
        include_reference=not args.exclude_reference,
        min_temp_c=args.min_temp_c,
        max_temp_c=args.max_temp_c,
        limit=args.limit,
    )
    if args.json:
        print(json.dumps({"count": len(rows), "records": rows}, indent=2))
    else:
        print(f"Matched {len(rows)} records:")
        for r in rows:
            print(
                f"  {r['record_id']} | {r['geo_code']} | {r['stage']} | {r['notation'] or r['energy_mwh']}"
            )
    return 0


def _cmd_chains(args: argparse.Namespace) -> int:
    records = _load_records(Path(args.input))
    if args.geo:
        records = [r for r in records if r.geo_code == args.geo]
    if args.source:
        records = [r for r in records if r.source_id == args.source]
    if args.chain_id:
        records = [r for r in records if r.chain_id == args.chain_id]
    chains = [c.to_flat_dict() for c in build_chain_views(records)][: args.limit]
    if args.json:
        print(json.dumps({"count": len(chains), "chains": chains}, indent=2))
    else:
        for c in chains:
            print(
                f"{c['chain_id']} ({c['geo_code']}, {c['sector_code']}): "
                f"final={c['final_energy_mwh']} MWh / {c['final_exergy_mwh']} MWh_ex -> "
                f"useful={c['useful_energy_mwh']} MWh / "
                f"{c['useful_exergy_mwh'] or (c['useful_exergy_mwh_low'], c['useful_exergy_mwh_high'])} MWh_ex "
                f"[{c['second_law_check']}]"
            )
    return 0


def _cmd_verify_notation(args: argparse.Namespace) -> int:
    try:
        parsed = parse_ledger_notation(args.notation)
        ok, detail = verify_ledger_notation(args.notation)
        payload = {
            "ok": ok,
            "notation": args.notation,
            "detail": detail,
            "unit": parsed.unit,
            "base_unit": parsed.base_unit,
            "energy_form": parsed.energy_form,
        }
    except ValueError as exc:
        ok, detail = False, str(exc)
        payload = {"ok": False, "notation": args.notation, "detail": detail}
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"{'PASS' if ok else 'FAIL'}: {detail}")
    return 0 if ok else 1


def _cmd_sources(args: argparse.Namespace) -> int:
    sources = load_sources()
    if args.json:
        print(json.dumps(sources, indent=2))
    else:
        for s in sources:
            print(
                f"{s['source_id']:16s} | {s['license']:28s} | redist={s['redistributable']} | "
                f"{s['status']:18s} | {s['name']}"
            )
    return 0


def _cmd_export_excel(args: argparse.Namespace) -> int:
    records = _load_records(Path(args.input))
    out = export_excel_v02(records, Path(args.output), max_data_rows=args.max_rows)
    print(f"Exported Exergy Ledger v{SPEC_VERSION} workbook -> {out}")
    return 0


def _cmd_ingest_local(args: argparse.Namespace) -> int:
    inp = Path(args.input)
    adapter = args.adapter
    if adapter == "iea":
        recs = ingest_iea_balances_csv(inp)
    elif adapter == "ei":
        recs = ingest_energy_institute_csv(inp)
    elif adapter == "xai4heat":
        recs = ingest_xai4heat_csv(inp)
    elif adapter == "heapo":
        recs = ingest_heapo_csv(inp)
    elif adapter == "nrel":
        recs = ingest_nrel_thermal_csv(inp, sink_c=args.sink_c)
    else:
        raise ValueError(f"unknown adapter {adapter!r}")
    validated, report = validate_records(recs, release_mode=False, annotate=True)
    out = _save_records(validated, Path(args.output))
    payload = {
        "adapter": adapter,
        "records": len(validated),
        "redistributable_values": sorted({r.redistributable for r in validated}),
        "output": str(out),
        "validation": {
            "passed": report.passed,
            "warned": report.warned,
            "failed": report.failed,
        },
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(
            f"Ingested {len(validated)} rows via {adapter} -> {out} (redistributable={payload['redistributable_values']})"
        )
    return 0 if report.ok else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="exergy-ledger",
        description="Open glocal physical-state energy-quality database CLI.",
    )
    sub = p.add_subparsers(dest="command", required=True)

    b = sub.add_parser(
        "build",
        help="Ingest raw open datasets, validate V01-V18, and publish artifacts.",
    )
    b.add_argument("--raw-dir", default="data/raw")
    b.add_argument("--output-dir", default="data/published")
    b.add_argument("--sink-c", type=float, default=CANONICAL_T0_C)
    b.add_argument("--years", default="2022,2023,2024,2025")
    b.add_argument("--include-regions", action="store_true")
    b.add_argument("--no-reference-physics", action="store_true")
    b.add_argument("--xai4heat-csv")
    b.add_argument("--heapo-csv")
    b.add_argument("--nrel-thermal-csv")
    b.add_argument("--download-missing", action="store_true")
    b.add_argument("--no-excel", action="store_true")
    b.add_argument("--no-reports", action="store_true")
    b.add_argument(
        "--web-dir", help="Optional web/ directory for browser explorer bundle"
    )
    b.add_argument("--allow-non-public", action="store_true")
    b.add_argument("--json", action="store_true")
    b.set_defaults(func=_cmd_build)

    v = sub.add_parser(
        "validate", help="Validate ledger records against rules V01-V18."
    )
    v.add_argument("input", help="Path to .sqlite, .parquet, .csv, or .jsonl")
    v.add_argument("--release-mode", action="store_true")
    v.add_argument("--json-schema", action="store_true")
    v.add_argument("--json", action="store_true")
    v.set_defaults(func=_cmd_validate)

    rc = sub.add_parser("recompute", help="One-command dead-state T0 recomputation.")
    rc.add_argument("--input", required=True)
    rc.add_argument("--output", required=True)
    rc.add_argument("--sink-c", type=float)
    rc.add_argument(
        "--geo-sink-map", help="Path to JSON mapping geo_code -> local T0 (C)"
    )
    rc.add_argument("--update-cooling-ambient", action="store_true")
    rc.add_argument("--json", action="store_true")
    rc.set_defaults(func=_cmd_recompute)

    q = sub.add_parser("query", help="Structured glocal query against SQLite database.")
    q.add_argument("--db", default="data/published/exergy_ledger.sqlite")
    q.add_argument("--geo")
    q.add_argument("--sector")
    q.add_argument("--stage")
    q.add_argument("--carrier")
    q.add_argument("--source")
    q.add_argument("--evidence-class")
    q.add_argument("--fidelity-tier")
    q.add_argument("--stream-type")
    q.add_argument("--year", type=int)
    q.add_argument(
        "--scope",
        choices=(
            "all",
            "canonical_leaf",
            "global_reconciled",
            "macro_balances",
            "facility_audit",
            "sector_thermal",
            "reference",
        ),
    )
    q.add_argument("--min-temp-c", type=float)
    q.add_argument("--max-temp-c", type=float)
    q.add_argument("--exclude-reference", action="store_true")
    q.add_argument("--limit", type=int, default=25)
    q.add_argument("--json", action="store_true")
    q.set_defaults(func=_cmd_query)

    ch = sub.add_parser(
        "chains", help="Inspect interval-aware multi-stage Chain Views."
    )
    ch.add_argument("--input", default="data/published/exergy_ledger.sqlite")
    ch.add_argument("--geo")
    ch.add_argument("--source")
    ch.add_argument("--chain-id")
    ch.add_argument("--limit", type=int, default=25)
    ch.add_argument("--json", action="store_true")
    ch.set_defaults(func=_cmd_chains)

    vn = sub.add_parser(
        "verify-notation", help="Re-derive and verify an Exergy Ledger notation string."
    )
    vn.add_argument("notation")
    vn.add_argument("--json", action="store_true")
    vn.set_defaults(func=_cmd_verify_notation)

    sr = sub.add_parser(
        "sources", help="List registered data sources and license statuses."
    )
    sr.add_argument("--json", action="store_true")
    sr.set_defaults(func=_cmd_sources)

    ex = sub.add_parser(
        "export-excel", help="Export Exergy Ledger v0.2 Excel workbook."
    )
    ex.add_argument("--input", default="data/published/exergy_ledger.sqlite")
    ex.add_argument(
        "--output",
        default=f"data/published/exergy_ledger_physical_schema_v{SPEC_VERSION}.xlsx",
    )
    ex.add_argument("--max-rows", type=int, default=500)
    ex.set_defaults(func=_cmd_export_excel)

    il = sub.add_parser(
        "ingest-local", help="Ingest a local file via restricted or telemetry adapter."
    )
    il.add_argument(
        "--adapter", choices=("iea", "ei", "xai4heat", "heapo", "nrel"), required=True
    )
    il.add_argument("--input", required=True)
    il.add_argument("--output", required=True)
    il.add_argument("--sink-c", type=float, default=CANONICAL_T0_C)
    il.add_argument("--json", action="store_true")
    il.set_defaults(func=_cmd_ingest_local)

    from .cli_ext import register_extended_commands

    register_extended_commands(sub)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
