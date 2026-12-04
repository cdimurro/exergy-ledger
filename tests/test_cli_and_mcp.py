"""End-to-end CLI and in-memory MCP server tests (no network port opened)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from exergy_ledger.cli import main as cli_main
from exergy_ledger.mcp_server import create_mcp_server


@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_cli_build_validate_recompute_query_chains_verify(tmp_path: Path, capsys):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    out_dir = tmp_path / "pub"

    # Build with deterministic reference physics (no network required)
    rc = cli_main(
        ["build", "--raw-dir", str(raw_dir), "--output-dir", str(out_dir), "--json"]
    )
    assert rc == 0
    built = json.loads(capsys.readouterr().out)
    assert built["records_published"] == 21
    assert built["validation"]["ok"] is True
    db_path = Path(built["artifacts"]["sqlite"])
    assert db_path.exists()
    assert Path(built["artifacts"]["manifest"]).exists()

    # Validate SQLite with release-mode + JSON Schema
    rc_val = cli_main(
        ["validate", str(db_path), "--release-mode", "--json-schema", "--json"]
    )
    assert rc_val == 0
    val_out = json.loads(capsys.readouterr().out)
    assert val_out["ok"] is True and val_out["json_schema_error_count"] == 0

    # One-command T0 recompute to 25 C
    recomp_path = tmp_path / "t25.jsonl"
    rc_rc = cli_main(
        [
            "recompute",
            "--input",
            str(db_path),
            "--output",
            str(recomp_path),
            "--sink-c",
            "25.0",
            "--json",
        ]
    )
    assert rc_rc == 0
    rc_out = json.loads(capsys.readouterr().out)
    assert rc_out["ok"] is True and rc_out["records"] == 21

    # Query & Chains & Sources & Verify-notation
    assert cli_main(["query", "--db", str(db_path), "--stage", "useful", "--json"]) == 0
    q_out = json.loads(capsys.readouterr().out)
    assert q_out["count"] >= 5

    assert (
        cli_main(
            [
                "chains",
                "--input",
                str(db_path),
                "--chain-id",
                "REF-HP-ISO-80C",
                "--json",
            ]
        )
        == 0
    )
    ch_out = json.loads(capsys.readouterr().out)
    assert ch_out["count"] == 1 and ch_out["chains"][0]["second_law_check"] == "OK"

    assert cli_main(["sources", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) >= 9

    assert (
        cli_main(
            [
                "verify-notation",
                "1000 MWh_th, fx >= 0.77 [Th > 1000 C, T0 = 20 C]",
                "--json",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert (
        cli_main(
            [
                "verify-notation",
                "1000 MWh_th, fx = 0.99 [Th = 100-400 C, T0 = 20 C]",
                "--json",
            ]
        )
        == 1
    )
    assert json.loads(capsys.readouterr().out)["ok"] is False


@pytest.mark.anyio
async def test_mcp_server_in_memory_tools(tmp_path: Path):
    Client = pytest.importorskip("mcp").Client
    out_dir = tmp_path / "pub"
    assert (
        cli_main(
            [
                "build",
                "--raw-dir",
                str(tmp_path / "empty_raw"),
                "--output-dir",
                str(out_dir),
                "--no-excel",
            ]
        )
        == 0
    )
    db_path = out_dir / "exergy_ledger.sqlite"

    server = create_mcp_server(db_path=db_path)
    async with Client(server, raise_exceptions=True) as client:
        listed = await client.list_tools()
        names = {t.name for t in listed.tools}
        assert names >= {
            "list_sources",
            "query_ledger",
            "get_chain_view",
            "find_electrification_opportunities",
            "recompute_t0_preview",
            "verify_notation",
            "analyze_exergy_wedge",
            "get_blindness_index",
            "match_symbiosis",
            "screen_thermal_storage",
            "run_exergy_benchmark",
        }

        src_res = await client.call_tool("list_sources", {})
        assert src_res.structured_content["ok"] is True
        assert src_res.structured_content["db_available"] is True

        q_res = await client.call_tool(
            "query_ledger",
            {"source_id": "SRC-REF-PHYSICS", "include_reference": True, "limit": 10},
        )
        assert q_res.structured_content["ok"] is True
        assert q_res.structured_content["count"] == 10

        ch_res = await client.call_tool(
            "get_chain_view", {"chain_id": "REF-GAS-BOILER-80C"}
        )
        assert ch_res.structured_content["ok"] is True
        assert ch_res.structured_content["chains"][0]["second_law_check"] == "OK"

        rc_res = await client.call_tool(
            "recompute_t0_preview", {"sink_c": 25.0, "limit": 5}
        )
        assert rc_res.structured_content["ok"] is True
        assert rc_res.structured_content["target_t0_c"] == 25.0

        vn_res = await client.call_tool(
            "verify_notation",
            {"notation": "1000 MWh_th, fx = 0.21-0.56 [Th = 100-400 C, T0 = 20 C]"},
        )
        assert vn_res.structured_content["ok"] is True

        wedge_res = await client.call_tool("analyze_exergy_wedge", {"limit": 5})
        assert wedge_res.structured_content["ok"] is True

        blind_res = await client.call_tool("get_blindness_index", {"top_n": 5})
        assert blind_res.structured_content["ok"] is True
        assert "bounty_board" in blind_res.structured_content

        sym_res = await client.call_tool("match_symbiosis", {"max_distance_km": 10.0})
        assert sym_res.structured_content["ok"] is True
        assert sym_res.structured_content["match_count"] >= 10

        stor_res = await client.call_tool(
            "screen_thermal_storage", {"storage_temps_c": [90.0, 600.0]}
        )
        assert stor_res.structured_content["ok"] is True
        assert len(stor_res.structured_content["tiers"]) == 2

        bench_res = await client.call_tool("run_exergy_benchmark", {})
        assert bench_res.structured_content["ok"] is True
        assert bench_res.structured_content["passed"] == 25


def test_extended_cli_subcommands(tmp_path: Path, capsys):
    out_dir = tmp_path / "pub"
    web_dir = tmp_path / "web"
    assert (
        cli_main(
            [
                "build",
                "--raw-dir",
                str(tmp_path / "empty_raw"),
                "--output-dir",
                str(out_dir),
                "--web-dir",
                str(web_dir),
                "--no-excel",
                "--json",
            ]
        )
        == 0
    )
    built = json.loads(capsys.readouterr().out)
    db_path = Path(built["artifacts"]["sqlite"])
    assert (web_dir / "data" / "explorer_bundle.json").exists()

    # Blindness index CLI
    assert cli_main(["blindness", "--db", str(db_path), "--json"]) == 0
    bl_out = json.loads(capsys.readouterr().out)
    assert "bounty_board" in bl_out and "blind_share_pct" in bl_out

    # Symbiosis CLI (reference assets)
    assert cli_main(["symbiosis", "--max-distance-km", "10", "--json"]) == 0
    sy_out = json.loads(capsys.readouterr().out)
    assert sy_out["asset_count"] == 10 and sy_out["match_count"] >= 10

    # Storage tiers CLI
    assert cli_main(["storage-tiers", "--temps", "90,300,1000", "--json"]) == 0
    st_out = json.loads(capsys.readouterr().out)
    assert len(st_out["tiers"]) == 3

    # Benchmark CLI (reference solver 25/25)
    assert cli_main(["benchmark", "--json"]) == 0
    bm_out = json.loads(capsys.readouterr().out)
    assert bm_out["passed"] == 25 and bm_out["total"] == 25

    # Validate community state pack CLI
    pack = (
        Path(__file__).resolve().parents[1]
        / "contributions"
        / "example_state_pack.json"
    )
    assert cli_main(["validate-pack", str(pack), "--json"]) == 0
    vp_out = json.loads(capsys.readouterr().out)
    assert vp_out["ok"] is True

    # Audit import bridge CLI (ENERGY STAR)
    es_csv = tmp_path / "es.csv"
    es_csv.write_text(
        "Property ID,Property Name,State,Year Ending,"
        "Electricity Use - Grid Purchase (kWh),Natural Gas Use (therms),"
        "Heating Setpoint (C),Boiler Efficiency\n"
        "ES-1,Civic Library,CA,2024,100000,5000,65,0.88\n",
        encoding="utf-8",
    )
    assert (
        cli_main(
            [
                "audit-import",
                "--bridge",
                "energy-star",
                "--input",
                str(es_csv),
                "--json",
            ]
        )
        == 0
    )
    au_out = json.loads(capsys.readouterr().out)
    assert au_out["validation_ok"] is True and au_out["records"] >= 2

    # Export web CLI
    assert (
        cli_main(
            ["export-web", "--db", str(db_path), "--web-dir", str(web_dir), "--json"]
        )
        == 0
    )
    assert "bundle_json" in json.loads(capsys.readouterr().out)
