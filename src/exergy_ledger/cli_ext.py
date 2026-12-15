"""Extended CLI subcommands for Mechanisms A-E (wedge, blindness, symbiosis, audits, web/API)."""

from __future__ import annotations

import argparse
from typing import Any

from ._cli_ext_commands import (
    _cmd_audit_import,
    _cmd_benchmark,
    _cmd_blindness,
    _cmd_download_db,
    _cmd_dynamic_t0,
    _cmd_export_web,
    _cmd_mcp,
    _cmd_resolve,
    _cmd_serve,
    _cmd_storage_tiers,
    _cmd_symbiosis,
    _cmd_validate_pack,
    _cmd_wedge,
)
from .constants import CANONICAL_T0_C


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
        help="Exact dataset release tag (default: v0.4.3, not the package version)",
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
