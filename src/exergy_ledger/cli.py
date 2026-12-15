"""Command-line interface for Exergy Ledger (build, validate, recompute, query, MCP)."""

from __future__ import annotations

import argparse
import sys
from typing import Sequence

from ._cli_commands import (
    _cmd_build,
    _cmd_chains,
    _cmd_export_excel,
    _cmd_ingest_local,
    _cmd_query,
    _cmd_recompute,
    _cmd_sources,
    _cmd_validate,
    _cmd_verify_notation,
)
from .constants import CANONICAL_T0_C, SPEC_VERSION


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
