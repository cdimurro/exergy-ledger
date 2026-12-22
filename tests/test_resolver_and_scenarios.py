"""Tests for Barrier 1 & 2 (plain gloss, distinguishability, temperature resolver),
labeled scenarios, per-source blindness denominators, verified EU heat report, and benchmark circularity guard.
"""

from __future__ import annotations

import json
from pathlib import Path

import anyio
import pytest

from exergy_ledger import (
    LedgerRecord,
    build_eu_industrial_heat_summary,
    compute_blindness_index,
    compute_quality,
    explain_distinguishability,
    format_plain_gloss,
    load_temperature_dictionary,
    read_sqlite_records,
    resolve_temperature_state,
    run_symbiosis_scenario,
    run_wedge_scenario,
    steam_saturation_c_from_pressure,
)
from exergy_ledger.benchmark import (
    evaluate_benchmark,
    load_benchmark,
    run_reference_solver,
)
from exergy_ledger.blindness import load_state_pack_schema
from exergy_ledger.cli import main as cli_main
from exergy_ledger.http_api import handle_api_request
from exergy_ledger.mcp_server import create_mcp_server
from exergy_ledger.pipeline import PipelineConfig, run_build
from exergy_ledger.vocab import load_record_schema

REPO_ROOT = Path(__file__).resolve().parents[1]
PUBLISHED_DB = REPO_ROOT / "data" / "published" / "exergy_ledger.sqlite"
WEB_DIR = REPO_ROOT / "web"


def test_temperature_dictionary_all_entries_cited_and_valid():
    entries = load_temperature_dictionary()
    assert len(entries) >= 33
    process_ids = {entry["process_id"] for entry in entries}
    assert {
        "soda_ash_trona_calcination",
        "gypsum_calcination_drywall",
        "automotive_paint_curing",
        "rubber_vulcanization_curing",
        "electronics_reflow_soldering",
        "bakery_oven_baking",
        "wastewater_anaerobic_digestion",
        "aluminum_hot_extrusion",
        "cast_iron_melting_holding",
    } <= process_ids
    for entry in entries:
        assert entry["process_id"]
        assert entry["label"]
        assert entry["citation"]
        assert entry["source_url"].startswith("https://")
        assert entry["temp_c_min"] > -273.15
        if entry["temp_c_max"] is not None:
            assert entry["temp_c_max"] >= entry["temp_c_min"]


def test_steam_saturation_pressure_iapws_if97():
    tsat_1atm, p_abs, ref_src = steam_saturation_c_from_pressure(
        pressure_bar_abs=1.01325
    )
    assert "IAPWS" in ref_src
    assert p_abs == pytest.approx(1.01325, abs=1e-4)
    assert tsat_1atm == pytest.approx(100.0, abs=0.2)

    tsat_10barg, p10_abs, _ = steam_saturation_c_from_pressure(pressure_bar_gauge=10.0)
    assert p10_abs == pytest.approx(11.01325, abs=1e-4)
    assert 183.0 <= tsat_10barg <= 185.0

    tsat_psi, _, _ = steam_saturation_c_from_pressure(pressure_psi_g=100.0)
    assert 169.0 <= tsat_psi <= 172.0


def test_resolve_temperature_state_precedence_and_honest_f0():
    # 1. Explicit measured supply + return -> F3 with no further question needed
    r_f3 = resolve_temperature_state(
        energy_mwh=1.0, source_c=80.0, return_c=60.0, sink_c=20.0
    )
    assert r_f3["ok"] is True
    assert r_f3["resolution_method"] == "measured_temperature"
    assert r_f3["fidelity_tier"] == "F3"
    assert r_f3["next_question"] is None

    # 2. Explicit measured isothermal temperature -> F2 + exact electricity-equivalent gloss
    r_meas = resolve_temperature_state(energy_mwh=1.0, source_c=80.0, sink_c=20.0)
    assert r_meas["ok"] is True
    assert r_meas["resolution_method"] == "measured_temperature"
    assert r_meas["fidelity_tier"] == "F2"
    assert r_meas["fx"] == pytest.approx(0.1699, abs=0.002)
    assert "0.17 MWh of electricity" in r_meas["plain_gloss"]
    assert "return temperature" in r_meas["next_question"].lower()

    # 3. Steam pressure -> IAPWS-IF97 saturation temperature
    r_press = resolve_temperature_state(energy_mwh=10.0, pressure_bar_gauge=10.0)
    assert r_press["resolution_method"] == "steam_pressure_to_saturation_temp"
    assert r_press["fidelity_tier"] == "F2"
    assert 183.0 <= r_press["source_c"] <= 185.0
    assert r_press["fx"] == pytest.approx(0.358, abs=0.005)

    # 4. Nameplate supply + return -> F3 nameplate
    r_np = resolve_temperature_state(
        energy_mwh=5.0, nameplate_supply_c=90.0, nameplate_return_c=70.0
    )
    assert r_np["resolution_method"] == "nameplate_temperature"
    assert r_np["fidelity_tier"] == "F3"
    assert 0.14 <= r_np["fx"] <= 0.18

    # 5. Cited dictionary lookup -> F1 bounded range
    r_dict = resolve_temperature_state(energy_mwh=10.0, process_key="pasteurization")
    assert r_dict["resolution_method"] == "cited_temperature_dictionary"
    assert r_dict["fidelity_tier"] == "F1"
    assert r_dict["citation"] is not None
    assert r_dict["fx_low"] < r_dict["fx_high"]

    # 6. Unknown thermal input -> widest honest [0, 1) F0 envelope + single question
    r_unk = resolve_temperature_state(energy_mwh=100.0, carrier="heat_unspecified")
    assert r_unk["resolution_method"] == "unresolved_f0"
    assert r_unk["fidelity_tier"] == "F0"
    assert r_unk["fx"] is None
    assert r_unk["widest_honest_bin"]["fx_low"] == 0.0
    assert r_unk["widest_honest_bin"]["fx_high"] == 1.0
    assert isinstance(r_unk["next_question"], str) and len(r_unk["next_question"]) > 10


def test_plain_gloss_and_explain_distinguishability():
    rec = compute_quality(
        LedgerRecord(
            record_id="GLOSS-80C",
            chain_id="GLOSS-80C",
            stage="useful",
            geo_code="REF",
            sector_code="C",
            end_use="process_heat",
            stream_type="heat",
            carrier="hot_water",
            energy_value=1.0,
            energy_unit="MWh_th",
            source_c=80.0,
            sink_c=20.0,
            temperature_basis="measured",
            exergy_method_id="thermal.carnot.constant_temperature.v1",
            fidelity_tier="F2",
            evidence_class="Reported",
        )
    )
    gloss = format_plain_gloss(rec)
    assert gloss is not None
    assert "1 MWh of 80 °C hot-water heat can do at most the work of 0.17" in gloss
    assert "MWh of electricity" in gloss

    dist = explain_distinguishability(rec)
    assert dist["status"]
    assert dist["basis"]
    assert "plain_gloss" in dist


def test_scenarios_and_verified_reports_and_benchmark_circularity():
    # Packaged schemas and benchmark must load without repo-root heuristics
    assert load_record_schema()["title"]
    assert load_state_pack_schema()["title"]

    if not PUBLISHED_DB.exists():
        pytest.skip("Published 8-source SQLite not present")
    recs = read_sqlite_records(PUBLISHED_DB)

    # Verified per-source F0 denominator breakdown (deduplicated non-overlapping scope)
    blind = compute_blindness_index(recs)
    assert blind["scope"] == "deduplicated_leaf_latest_year"
    assert "by_source" in blind
    # Deduplicated empirical energy must sit well below raw multi-year/multi-stage sum
    assert blind["total_empirical_energy_mwh"] < 150_000 * 1e6
    src_ids = {row["source_id"] for row in blind["by_source"]}
    assert {"SRC-IHEU", "SRC-EUROSTAT", "SRC-EIA-SEDS"}.issubset(src_ids)

    # Verified EU industrial heat quality summary (dual total vs banded denominator)
    eu_heat = build_eu_industrial_heat_summary(recs)
    assert eu_heat["layer"] == "verified_empirical_core"
    assert eu_heat["total_useful_heat_twh"] > 1000.0
    assert eu_heat["unspecified_f0_share_pct"] > 40.0
    assert (
        eu_heat["below_fx_0_21_share_of_banded_pct"]
        > eu_heat["below_fx_0_21_share_pct"]
    )
    assert 0.0 < eu_heat["below_fx_0_21_share_pct"] < 100.0

    # Labeled modeled scenarios
    wedge = run_wedge_scenario(recs, geo_code="EU27")
    assert wedge["layer"] == "modeled_scenario"
    assert wedge["is_verified_empirical_core"] is False
    assert len(wedge["assumptions_table"]) >= 4
    assert {"conservative", "baseline", "optimistic"}.issubset(
        wedge["sensitivity_ranges"].keys()
    )

    sym = run_symbiosis_scenario(max_distance_km=10.0)
    assert sym["layer"] == "modeled_scenario"
    assert sym["is_verified_empirical_core"] is False
    assert sym["synthetic_archetypes_used"] is True
    assert len(sym["assumptions_table"]) >= 3

    # De-circularized benchmark
    bench = load_benchmark()
    preds = run_reference_solver(bench)
    eval_res = evaluate_benchmark(preds, bench)
    assert eval_res["suite_status"] == "draft_unreviewed_self_consistency_suite"
    assert eval_res["expert_reviewed"] is False
    assert eval_res["llm_runs_recorded"] == 0
    assert eval_res["held_out_split_status"] == "stub_pending_external_authoring"
    assert "self-consistency" in eval_res["circularity_warning"].lower()


def test_cli_resolve_http_resolve_and_12_tool_mcp(tmp_path: Path, capsys):
    # CLI resolve: dictionary list + pressure + unresolved
    assert cli_main(["resolve", "--list-dictionary", "--json"]) == 0
    d_out = json.loads(capsys.readouterr().out)
    assert d_out["count"] >= 20

    assert (
        cli_main(["resolve", "--pressure-bar-g", "10", "--energy-mwh", "5", "--json"])
        == 0
    )
    p_out = json.loads(capsys.readouterr().out)
    assert p_out["resolution_method"] == "steam_pressure_to_saturation_temp"

    assert cli_main(["resolve", "--json"]) == 0
    u_out = json.loads(capsys.readouterr().out)
    assert u_out["fidelity_tier"] == "F0"
    assert u_out["next_question"] is not None

    # Use published DB if available, otherwise build a fresh reference DB for clean-checkout CI
    if PUBLISHED_DB.exists():
        target_db = PUBLISHED_DB
    else:
        res = run_build(
            PipelineConfig(
                raw_dir=tmp_path / "empty_raw",
                output_dir=tmp_path / "pub",
                export_excel=False,
            )
        )
        target_db = Path(res.artifacts["sqlite"])

    # HTTP /api/v1/resolve
    st, _, body = handle_api_request(
        "GET",
        "/api/v1/resolve?process_key=pasteurization&energy_mwh=10",
        db_path=target_db,
        web_dir=WEB_DIR,
    )
    assert st == 200
    payload = json.loads(body)
    assert payload["resolution_method"] == "cited_temperature_dictionary"
    assert payload["citation"] is not None

    # MCP 12-tool check
    Client = pytest.importorskip("mcp").Client

    async def _check_mcp():
        server = create_mcp_server(target_db)
        async with Client(server, raise_exceptions=True) as client:
            tools = await client.list_tools()
            names = {t.name for t in tools.tools}
            assert len(names) == 18
            assert {
                "resolve_temperature_state",
                "describe_ledger",
                "summarize_ledger",
            } <= names
            res = await client.call_tool(
                "resolve_temperature_state",
                {"process_key": "pasteurization", "energy_mwh": 10.0},
            )
            assert res.structured_content["ok"] is True
            assert (
                res.structured_content["resolution_method"]
                == "cited_temperature_dictionary"
            )

    anyio.run(_check_mcp)
