"""CLI subcommands for companion cost tables and unit-safe accounting."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .accounting import compute_fuel_to_service_cost
from .companion_export import export_companion_bundle
from .companion_storage import (
    COMPANION_TABLES,
    export_companion_csv,
    query_companion_table,
    write_companion_tables,
)
from .ingesters.companion_itac import ingest_itac_projects, ingest_itac_tariffs
from .ingesters.hplib_heat_pumps import (
    build_reference_companion_records,
    ingest_hplib_csv,
)
from .units_adapter import convert_energy_unit


def _emit(payload: dict[str, Any], as_json: bool, summary: str) -> None:
    print(json.dumps(payload, indent=2) if as_json else summary)


def _cmd_companion_build(args: argparse.Namespace) -> int:
    ref = build_reference_companion_records()
    prices: list[Any] = []
    projects: list[Any] = []
    equipment = list(ref["equipment"])
    services = list(ref["services"])

    if args.itac_zip:
        itac_path = Path(args.itac_zip)
        prices = ingest_itac_tariffs(
            itac_path,
            min_fy=args.min_fy,
            limit=args.itac_limit,
        )
        projects = ingest_itac_projects(
            itac_path,
            min_fy=args.min_fy,
            limit=args.itac_limit,
        )

    if args.hplib_csv:
        redist = "Y" if args.hplib_redistributable_confirmed else "N"
        equipment.extend(
            ingest_hplib_csv(
                Path(args.hplib_csv),
                redistributable=redist,
                max_rows=args.hplib_limit,
            )
        )

    counts = write_companion_tables(
        Path(args.db),
        prices=prices,
        services=services,
        equipment=equipment,
        projects=projects,
    )
    payload = {"ok": True, "db": str(args.db), "counts": counts}
    _emit(payload, args.json, f"Wrote companion tables -> {args.db}: {counts}")
    return 0


def _cmd_companion_query(args: argparse.Namespace) -> int:
    rows = query_companion_table(
        Path(args.db),
        args.table,
        geo_code=args.geo,
        carrier=args.carrier,
        source_id=args.source,
        public_only=not args.include_restricted,
        limit=args.limit,
    )
    if args.csv_out:
        Path(args.csv_out).write_text(export_companion_csv(rows), encoding="utf-8")
    payload = {
        "ok": True,
        "table": args.table,
        "public_only": not args.include_restricted,
        "count": len(rows),
        "rows": rows,
    }
    _emit(payload, args.json, f"{args.table}: {len(rows)} row(s)")
    return 0


def _cmd_unit_convert(args: argparse.Namespace) -> int:
    conv = convert_energy_unit(
        args.value,
        args.unit,
        heat_content_mmbtu_per_unit=args.heat_content,
        hhv_to_lhv_ratio=args.hhv_to_lhv,
        price_basis=args.price_basis,
        target_basis=args.target_basis,
    )
    payload: dict[str, Any] = {"conversion": conv}
    if args.price_per_unit is not None:
        payload["service_cost"] = compute_fuel_to_service_cost(
            input_price=args.price_per_unit,
            input_unit=args.unit,
            delivered_efficiency=args.efficiency,
            hhv_to_lhv_ratio=args.hhv_to_lhv,
            price_basis=args.price_basis,
            target_basis=args.target_basis,
            scope=args.scope,
        )
    ok = bool(conv.get("ok"))
    _emit(
        payload,
        args.json,
        f"{args.value} {args.unit} -> {conv.get('value')} MWh ({conv.get('status')})",
    )
    return 0 if ok else 1


def _cmd_companion_export(args: argparse.Namespace) -> int:
    snapshot = export_companion_bundle(
        Path(args.web_dir),
        raw_dir=Path(args.raw_dir) if args.raw_dir else None,
        db_path=Path(args.db) if args.db else None,
        max_rows_per_tab=args.max_rows,
    )
    counts = snapshot["meta"]["counts"]
    payload = {"ok": True, "web_dir": str(args.web_dir), "counts": counts}
    _emit(
        payload, args.json, f"Exported companion snapshot -> {args.web_dir}: {counts}"
    )
    return 0


def register_companion_commands(sub: argparse._SubParsersAction[Any]) -> None:
    """Attach companion database and unit-accounting CLI commands."""
    cb = sub.add_parser(
        "companion-build",
        help="Add or refresh additive companion tables in SQLite.",
    )
    cb.add_argument("--db", default="data/published/exergy_ledger.sqlite")
    cb.add_argument("--itac-zip", help="Optional DOE ITAC .zip or .xlsx workbook path")
    cb.add_argument("--min-fy", type=int, default=2018)
    cb.add_argument("--itac-limit", type=int, default=5000)
    cb.add_argument("--hplib-csv", help="Optional FZJ hplib CSV path")
    cb.add_argument("--hplib-limit", type=int, default=2000)
    cb.add_argument(
        "--hplib-redistributable-confirmed",
        action="store_true",
        help="Set redistributable='Y' on hplib rows only after license verification",
    )
    cb.add_argument("--json", action="store_true")
    cb.set_defaults(func=_cmd_companion_build)

    cq = sub.add_parser(
        "companion-query",
        help="Query additive companion tables with public release filtering.",
    )
    cq.add_argument("--db", default="data/published/exergy_ledger.sqlite")
    cq.add_argument("--table", choices=sorted(COMPANION_TABLES), required=True)
    cq.add_argument("--geo")
    cq.add_argument("--carrier")
    cq.add_argument("--source")
    cq.add_argument("--limit", type=int, default=50)
    cq.add_argument("--include-restricted", action="store_true")
    cq.add_argument("--csv-out")
    cq.add_argument("--json", action="store_true")
    cq.set_defaults(func=_cmd_companion_query)

    uc = sub.add_parser(
        "unit-convert",
        help="Convert energy units and compute one-job service cost.",
    )
    uc.add_argument("--value", type=float, required=True)
    uc.add_argument("--unit", required=True)
    uc.add_argument("--carrier", default="natural_gas")
    uc.add_argument("--price-per-unit", type=float)
    uc.add_argument("--efficiency", type=float)
    uc.add_argument("--heat-content", type=float)
    uc.add_argument("--hhv-to-lhv", type=float)
    uc.add_argument("--price-basis")
    uc.add_argument("--target-basis")
    uc.add_argument("--scope", default="energy_charges_only")
    uc.add_argument("--json", action="store_true")
    uc.set_defaults(func=_cmd_unit_convert)

    ce = sub.add_parser(
        "companion-export",
        help="Export public companion_snapshot.json/.js for the web explorer.",
    )
    ce.add_argument("--raw-dir", default="data/raw")
    ce.add_argument("--db", default="data/published/exergy_ledger.sqlite")
    ce.add_argument("--web-dir", default="web")
    ce.add_argument("--max-rows", type=int, default=300)
    ce.add_argument("--json", action="store_true")
    ce.set_defaults(func=_cmd_companion_export)
