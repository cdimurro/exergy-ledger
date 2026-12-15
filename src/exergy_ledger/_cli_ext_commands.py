"""Command handlers for the extended CLI subcommands (Mechanisms A-E)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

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
    from .db_cache import PublishedDatabaseError, dataset_version, download_published_db

    try:
        version = dataset_version(args.version)
        path = download_published_db(args.output, version=version, force=args.force)
    except (PublishedDatabaseError, ValueError) as exc:
        if args.json:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error_code": "dataset_verification_failed",
                        "error": str(exc),
                    }
                )
            )
        else:
            print(f"exergy-ledger: {exc}", file=sys.stderr)
        return 1
    payload = {
        "ok": True,
        "db_path": str(path),
        "bytes": path.stat().st_size,
        "dataset_version": f"v{version}",
        "sha256_verified": True,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"Verified dataset v{version} -> {path} ({payload['bytes']:,} bytes)")
    return 0
