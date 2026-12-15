"""Extended CLI subcommands for Mechanisms A-E (wedge, blindness, symbiosis, audits, web/API)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .benchmark import evaluate_benchmark, load_benchmark, run_reference_solver
from .blindness import (
    compute_blindness_index,
    render_blindness_markdown,
    validate_state_pack,
)
from .bridges import (
    generate_audit_roadmap,
    import_energy_star_csv,
    import_ghg_protocol_csv,
    import_iso50001_audit_csv,
    render_audit_roadmap_markdown,
)
from .constants import CANONICAL_T0_C
from .dynamic_t0 import (
    evaluate_dynamic_thermal_profile,
    load_weather_csv,
    screen_thermal_storage_tiers,
)
from .http_api import serve_http
from .resolver import load_temperature_dictionary, resolve_temperature_state
from .scenarios import run_symbiosis_scenario, run_wedge_scenario
from .storage import read_sqlite_records, write_jsonl
from .symbiosis import load_assets_csv
from .validation import validate_records
from .web_export import export_web_bundle
from .wedge_report import render_wedge_markdown


def _cmd_wedge(args: argparse.Namespace) -> int:
    records = read_sqlite_records(Path(args.db))
    payload = run_wedge_scenario(
        records,
        geo_code=args.geo,
        sector_code=args.sector,
        max_temp_c=args.max_temp_c,
    )
    if args.limit and isinstance(payload.get("top_opportunities"), list):
        payload["top_opportunities"] = payload["top_opportunities"][: args.limit]
    md = render_wedge_markdown(payload)
    if args.output_md:
        Path(args.output_md).write_text(md, encoding="utf-8")
    if args.output_json:
        Path(args.output_json).write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8"
        )
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(md)
    return 0


def _cmd_blindness(args: argparse.Namespace) -> int:
    records = read_sqlite_records(Path(args.db))
    if args.geo:
        records = [r for r in records if r.geo_code == args.geo]
    payload = compute_blindness_index(records, group_by=args.group_by)
    md = render_blindness_markdown(payload, top_n=args.top)
    if args.output_md:
        Path(args.output_md).write_text(md, encoding="utf-8")
    if args.json:
        out = {**payload, "bounty_board": payload["bounty_board"][: args.top]}
        print(json.dumps(out, indent=2))
    else:
        print(md)
    return 0


def _cmd_validate_pack(args: argparse.Namespace) -> int:
    res = validate_state_pack(Path(args.pack))
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(
            f"State pack {res.get('pack_id')}: ok={res['ok']} "
            f"(records={res.get('record_count', 0)}, errors={len(res.get('errors', []))})"
        )
    return 0 if res["ok"] else 1


def _cmd_symbiosis(args: argparse.Namespace) -> int:
    assets = load_assets_csv(Path(args.assets_csv)) if args.assets_csv else None
    payload = run_symbiosis_scenario(
        assets,
        max_distance_km=args.max_distance_km,
        min_pinch_k=args.min_pinch_k,
        allow_heat_pump_boost=not args.direct_only,
        sink_c=args.sink_c,
        limit=args.limit,
    )
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(
            f"[SCENARIO: {payload['data_basis']}] Matched {payload['match_count']} pairs "
            f"across {payload['asset_count']} assets:"
        )
        for m in payload["matches"]:
            print(
                f"  {m['source_name']} ({m['source_temp_c']:.0f}C) -> {m['sink_name']} "
                f"({m['sink_temp_c']:.0f}C) | {m['distance_km']:.2f} km | {m['mode']} | "
                f"{m['matched_heat_mwh']:,.0f} MWh_th | {m['matched_exergy_mwh']:,.0f} MWh_x"
            )
    return 0


def _cmd_resolve(args: argparse.Namespace) -> int:
    if args.list_dictionary:
        entries = load_temperature_dictionary()
        if args.json:
            print(json.dumps({"count": len(entries), "entries": entries}, indent=2))
        else:
            for e in entries:
                hi = "open" if e["temp_c_max"] is None else f"{e['temp_c_max']:g}"
                print(
                    f"  {e['process_id']:<36} {e['temp_c_min']:>6g}-{hi:<6} C | {e['citation']}"
                )
        return 0
    res = resolve_temperature_state(
        energy_mwh=args.energy_mwh,
        carrier=args.carrier,
        stream_type=args.stream_type,
        end_use=args.end_use,
        sector_code=args.sector,
        sink_c=args.sink_c,
        source_c=args.source_c,
        return_c=args.return_c,
        cold_service_c=args.cold_service_c,
        ambient_sink_c=args.ambient_sink_c,
        setpoint_c=args.setpoint_c,
        pressure_bar_abs=args.pressure_bar_abs,
        pressure_bar_gauge=args.pressure_bar_g,
        pressure_psi_g=args.pressure_psi_g,
        nameplate_supply_c=args.nameplate_supply_c,
        nameplate_return_c=args.nameplate_return_c,
        nameplate_pressure_bar_g=args.nameplate_pressure_bar_g,
        process_key=args.process_key,
    )
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(
            f"[{res['fidelity_tier']} / {res['resolution_method']}] {res['plain_gloss']}"
        )
        if res.get("notation"):
            print(f"Notation: {res['notation']}")
        if res.get("citation"):
            print(f"Source:   {res['citation']}")
        if res.get("next_question"):
            print(f"Next Q:   {res['next_question']}")
    return 0


def _cmd_storage_tiers(args: argparse.Namespace) -> int:
    temps = [float(x.strip()) for x in args.temps.split(",") if x.strip()]
    tiers = screen_thermal_storage_tiers(
        temps,
        sink_c=args.sink_c,
        thermal_loss_fraction=args.loss_fraction,
    )
    if args.json:
        print(json.dumps({"sink_c": args.sink_c, "tiers": tiers}, indent=2))
    else:
        for t in tiers:
            print(
                f"{t['storage_temp_c']:>6.0f} C | fx={t['fx_thermal']:.4f} | "
                f"elec->heat RTE_x={t['rte_exergy_resistance_to_heat']:.4f} | "
                f"Carnot-battery RTE_x={t['rte_exergy_carnot_battery_elec_out']:.4f}"
            )
    return 0


def _cmd_dynamic_t0(args: argparse.Namespace) -> int:
    records = read_sqlite_records(Path(args.db))
    target = next((r for r in records if r.record_id == args.record_id), None)
    if target is None:
        raise ValueError(f"record_id {args.record_id!r} not found in {args.db}")
    weather = load_weather_csv(Path(args.weather_csv))
    res = evaluate_dynamic_thermal_profile(
        target, weather, eta_second_law=args.eta_second_law
    )
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(
            f"{args.record_id}: {res['timesteps']} steps | "
            f"fx=[{res['fx_min']:.4f}, {res['fx_max']:.4f}] | "
            f"COP_min={res['hp_cop_min']} COP_max={res['hp_cop_max']}"
        )
    return 0


def _cmd_audit_import(args: argparse.Namespace) -> int:
    src = Path(args.input)
    if args.bridge == "energy-star":
        recs = import_energy_star_csv(src, sink_c=args.sink_c)
    elif args.bridge == "iso50001":
        recs = import_iso50001_audit_csv(src, sink_c=args.sink_c)
    else:
        recs = import_ghg_protocol_csv(src, sink_c=args.sink_c)
    validated, report = validate_records(recs, release_mode=False, annotate=True)
    roadmap = generate_audit_roadmap(validated)
    md = render_audit_roadmap_markdown(roadmap)
    if args.output_jsonl:
        write_jsonl(validated, Path(args.output_jsonl))
    if args.output_md:
        Path(args.output_md).write_text(md, encoding="utf-8")
    payload = {
        "bridge": args.bridge,
        "records": len(validated),
        "validation_ok": report.ok,
        "roadmap": roadmap,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(md)
    return 0 if report.ok else 1


def _cmd_benchmark(args: argparse.Namespace) -> int:
    bench = load_benchmark(Path(args.benchmark_file) if args.benchmark_file else None)
    preds = (
        json.loads(Path(args.predictions).read_text(encoding="utf-8"))
        if args.predictions
        else run_reference_solver(bench)
    )
    result = evaluate_benchmark(preds, bench)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(
            f"{result['benchmark_id']}: {result['passed']}/{result['total']} "
            f"({result['accuracy_pct']:.1f}%)"
        )
        for cat, stats in result["by_category"].items():
            print(
                f"  {cat}: {stats['passed']}/{stats['total']} ({stats['accuracy_pct']:.1f}%)"
            )
    return 0 if result["passed"] == result["total"] else 1


def _cmd_export_web(args: argparse.Namespace) -> int:
    pq = Path(args.parquet) if args.parquet else None
    web_dir = Path(args.web_dir)
    bundle = export_web_bundle(
        Path(args.db),
        web_dir,
        parquet_path=pq,
        max_table_rows=args.max_rows,
    )
    bundle_path = web_dir / "data" / "explorer_bundle.json"
    summary = {
        "bundle_json": str(bundle_path),
        "total_records": bundle["meta"]["total_records"],
        "table_rows_exported": len(bundle["records"]),
        "parquet_available": bundle["meta"]["parquet_available"],
    }
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(
            f"Exported web bundle -> {bundle_path} "
            f"({summary['table_rows_exported']}/{summary['total_records']} rows)"
        )
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    serve_http(
        Path(args.db),
        Path(args.web_dir),
        host=args.host,
        port=args.port,
    )
    return 0


def _cmd_mcp(args: argparse.Namespace) -> int:
    from .mcp_server import main as mcp_main

    forwarded: list[str] = []
    if args.db:
        forwarded.extend(["--db", args.db])
    if args.include_companion:
        forwarded.append("--include-companion")
    if args.no_auto_download:
        forwarded.append("--no-auto-download")
    return int(mcp_main(forwarded))


def _cmd_download_db(args: argparse.Namespace) -> int:
    from .db_cache import download_published_db

    path = download_published_db(
        args.output,
        version=args.version,
        force=args.force,
    )
    payload = {
        "ok": True,
        "db_path": str(path),
        "bytes": path.stat().st_size,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"Published database ready -> {path} ({payload['bytes']:,} bytes)")
    return 0


def register_extended_commands(sub: argparse._SubParsersAction[Any]) -> None:
    """Attach Mechanisms A-E subcommands onto the main CLI parser."""
    w = sub.add_parser(
        "wedge", help="Analyze Exergy Wedge electrification opportunities."
    )
    w.add_argument("--db", default="data/published/exergy_ledger.sqlite")
    w.add_argument("--geo")
    w.add_argument("--sector")
    w.add_argument("--max-temp-c", type=float)
    w.add_argument("--limit", type=int, default=50)
    w.add_argument("--output-md")
    w.add_argument("--output-json")
    w.add_argument("--json", action="store_true")
    w.set_defaults(func=_cmd_wedge)

    bl = sub.add_parser(
        "blindness", help="Compute Exergy Blindness Index (F0 leaderboard)."
    )
    bl.add_argument("--db", default="data/published/exergy_ledger.sqlite")
    bl.add_argument("--geo")
    bl.add_argument(
        "--group-by",
        choices=("geo_source_carrier", "geo", "source", "carrier"),
        default="geo_source_carrier",
    )
    bl.add_argument("--top", type=int, default=20)
    bl.add_argument("--output-md")
    bl.add_argument("--json", action="store_true")
    bl.set_defaults(func=_cmd_blindness)

    vp = sub.add_parser(
        "validate-pack", help="Validate a community Physical State Pack JSON."
    )
    vp.add_argument("pack")
    vp.add_argument("--json", action="store_true")
    vp.set_defaults(func=_cmd_validate_pack)

    sy = sub.add_parser(
        "symbiosis", help="Spatial waste-heat pinch & symbiosis matcher."
    )
    sy.add_argument("--assets-csv")
    sy.add_argument("--max-distance-km", type=float, default=10.0)
    sy.add_argument("--min-pinch-k", type=float, default=10.0)
    sy.add_argument("--sink-c", type=float, default=CANONICAL_T0_C)
    sy.add_argument("--direct-only", action="store_true")
    sy.add_argument("--limit", type=int, default=25)
    sy.add_argument("--json", action="store_true")
    sy.set_defaults(func=_cmd_symbiosis)

    st = sub.add_parser("storage-tiers", help="Screen thermal storage exergy tiers.")
    st.add_argument("--temps", default="90,150,300,600,1000")
    st.add_argument("--sink-c", type=float, default=CANONICAL_T0_C)
    st.add_argument("--loss-fraction", type=float, default=0.05)
    st.add_argument("--json", action="store_true")
    st.set_defaults(func=_cmd_storage_tiers)

    dt = sub.add_parser(
        "dynamic-t0", help="Evaluate dynamic T0(x,t) profile from weather CSV."
    )
    dt.add_argument("--db", default="data/published/exergy_ledger.sqlite")
    dt.add_argument("--record-id", required=True)
    dt.add_argument("--weather-csv", required=True)
    dt.add_argument("--eta-second-law", type=float, default=0.45)
    dt.add_argument("--json", action="store_true")
    dt.set_defaults(func=_cmd_dynamic_t0)

    au = sub.add_parser(
        "audit-import", help="Import ENERGY STAR, ISO 50001, or GHG CSV."
    )
    au.add_argument(
        "--bridge", choices=("energy-star", "iso50001", "ghg"), required=True
    )
    au.add_argument("--input", required=True)
    au.add_argument("--output-jsonl")
    au.add_argument("--output-md")
    au.add_argument("--sink-c", type=float, default=CANONICAL_T0_C)
    au.add_argument("--json", action="store_true")
    au.set_defaults(func=_cmd_audit_import)

    bm = sub.add_parser(
        "benchmark",
        help="Run draft 25-case self-consistency suite (or grade external predictions).",
    )
    bm.add_argument("--benchmark-file")
    bm.add_argument("--predictions")
    bm.add_argument("--json", action="store_true")
    bm.set_defaults(func=_cmd_benchmark)

    rs = sub.add_parser(
        "resolve",
        help="Resolve temperature/pressure/nameplate/dictionary state and plain gloss.",
    )
    rs.add_argument("--energy-mwh", type=float, default=1.0)
    rs.add_argument("--carrier", default="heat_unspecified")
    rs.add_argument("--stream-type")
    rs.add_argument("--end-use", default="process_heat")
    rs.add_argument("--sector")
    rs.add_argument("--sink-c", type=float, default=CANONICAL_T0_C)
    rs.add_argument("--source-c", type=float)
    rs.add_argument("--return-c", type=float)
    rs.add_argument("--cold-service-c", type=float)
    rs.add_argument("--ambient-sink-c", type=float)
    rs.add_argument("--setpoint-c", type=float)
    rs.add_argument("--pressure-bar-abs", type=float)
    rs.add_argument("--pressure-bar-g", type=float)
    rs.add_argument("--pressure-psi-g", type=float)
    rs.add_argument("--nameplate-supply-c", type=float)
    rs.add_argument("--nameplate-return-c", type=float)
    rs.add_argument("--nameplate-pressure-bar-g", type=float)
    rs.add_argument("--process-key")
    rs.add_argument("--list-dictionary", action="store_true")
    rs.add_argument("--json", action="store_true")
    rs.set_defaults(func=_cmd_resolve)

    ew = sub.add_parser("export-web", help="Export static browser explorer bundle.")
    ew.add_argument("--db", default="data/published/exergy_ledger.sqlite")
    ew.add_argument("--web-dir", default="web")
    ew.add_argument("--parquet", default="data/published/exergy_ledger.parquet")
    ew.add_argument("--max-rows", type=int, default=2500)
    ew.add_argument("--json", action="store_true")
    ew.set_defaults(func=_cmd_export_web)

    sv = sub.add_parser("serve", help="Serve interactive browser explorer + REST API.")
    sv.add_argument("--db", default="data/published/exergy_ledger.sqlite")
    sv.add_argument("--web-dir", default="web")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8080)
    sv.set_defaults(func=_cmd_serve)

    dl = sub.add_parser(
        "download-db",
        help="Download and SHA-256-verify the published SQLite database into the local cache.",
    )
    dl.add_argument(
        "--output", default=None, help="Destination path for exergy_ledger.sqlite"
    )
    dl.add_argument(
        "--version",
        default=None,
        help="Release version tag (defaults to package version)",
    )
    dl.add_argument(
        "--force", action="store_true", help="Re-download even if cached file exists"
    )
    dl.add_argument("--json", action="store_true")
    dl.set_defaults(func=_cmd_download_db)

    mc = sub.add_parser(
        "mcp",
        help="Run the zero-dependency stdio JSON-RPC MCP server.",
    )
    mc.add_argument("--db", default=None, help="Path to exergy_ledger.sqlite")
    mc.add_argument(
        "--include-companion",
        action="store_true",
        help="Expose optional cost/benchmark companion MCP tools.",
    )
    mc.add_argument(
        "--no-auto-download",
        action="store_true",
        help="Disable automatic download of the published SQLite database when missing.",
    )
    mc.set_defaults(func=_cmd_mcp)

    from .cli_companion import register_companion_commands

    register_companion_commands(sub)
