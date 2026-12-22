"""Tests for database polish, NREL/XAI4HEAT live ingesters, SQLite views, and MCP agent navigation."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import anyio
import pytest

from exergy_ledger._mcp_discovery import describe_ledger_db, summarize_ledger_db
from exergy_ledger.cli import main as cli_main
from exergy_ledger.http_api import _records_filtered
from exergy_ledger.ingesters import (
    ingest_doe_itac,
    ingest_nrel_thermal_archive,
    ingest_xai4heat_zip,
)
from exergy_ledger.mcp_server import create_mcp_server
from exergy_ledger.models import LedgerRecord
from exergy_ledger.quality import compute_quality
from exergy_ledger.storage import query_sqlite, write_sqlite
from exergy_ledger.validation import validate_records

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = REPO_ROOT / "data" / "raw"
PUBLISHED_DIR = REPO_ROOT / "data" / "published"


def _sample_db(tmp_path: Path) -> Path:
    recs = [
        compute_quality(
            LedgerRecord(
                record_id="EU-AGG-1",
                chain_id="CH-EU",
                stage="useful",
                geo_code="EU27",
                geo_scheme="ISO3166-1-a3",
                sector_code="20",
                sector_scheme="ISIC4",
                end_use="process_heat",
                period_start="2021-01-01",
                period_end="2021-12-31",
                stream_type="heat",
                carrier="heat_unspecified",
                energy_basis="NA",
                energy_value=500.0,
                energy_unit="MWh_th",
                source_c_min=100.0,
                source_c_max=400.0,
                sink_c=20.0,
                temperature_basis="bin_bounds",
                boundary_type="regional_aggregate",
                operating_basis="annual_average",
                exergy_method_id="thermal.carnot.constant_temperature.v1",
                fidelity_tier="F1",
                evidence_class="Bounded",
                source_id="SRC-IHEU",
                source_record_ref="test#1",
                source_value=500.0,
                source_unit="MWh",
                source_label="EU27 Chemicals 100-400 C",
                license="CC-BY-4.0",
                redistributable="Y",
                retrieved_date="2026-04-01",
                data_quality_flag="ok",
            )
        ),
        compute_quality(
            LedgerRecord(
                record_id="DE-LEAF-1",
                chain_id="CH-DE",
                stage="useful",
                geo_code="DEU",
                geo_scheme="ISO3166-1-a3",
                sector_code="20",
                sector_scheme="ISIC4",
                end_use="process_heat",
                period_start="2021-01-01",
                period_end="2021-12-31",
                stream_type="heat",
                carrier="heat_unspecified",
                energy_basis="NA",
                energy_value=200.0,
                energy_unit="MWh_th",
                source_c_min=100.0,
                source_c_max=400.0,
                sink_c=20.0,
                temperature_basis="bin_bounds",
                boundary_type="sector_aggregate",
                operating_basis="annual_average",
                exergy_method_id="thermal.carnot.constant_temperature.v1",
                fidelity_tier="F1",
                evidence_class="Bounded",
                source_id="SRC-IHEU",
                source_record_ref="test#2",
                source_value=200.0,
                source_unit="MWh",
                source_label="DEU Chemicals 100-400 C",
                license="CC-BY-4.0",
                redistributable="Y",
                retrieved_date="2026-04-01",
                data_quality_flag="ok",
            )
        ),
        compute_quality(
            LedgerRecord(
                record_id="DE-ELEC-2024",
                chain_id="CH-EMB-DE",
                stage="final",
                geo_code="DEU",
                geo_scheme="ISO3166-1-a3",
                sector_code="TOTAL",
                sector_scheme="ISIC4",
                period_start="2024-01-01",
                period_end="2024-12-31",
                stream_type="electricity",
                carrier="electricity",
                energy_basis="NA",
                energy_value=1000.0,
                energy_unit="MWh_e",
                boundary_type="national",
                operating_basis="annual_average",
                exergy_method_id="electricity.work_equivalent.v1",
                fidelity_tier="F1",
                evidence_class="Reported",
                source_id="SRC-EMBER",
                source_record_ref="test#3",
                source_value=1000.0,
                source_unit="MWh",
                source_label="DEU Electricity Demand 2024",
                license="CC-BY-4.0",
                redistributable="Y",
                retrieved_date="2026-04-01",
                data_quality_flag="ok",
            )
        ),
    ]
    return write_sqlite(recs, [], tmp_path / "polish.sqlite")


def test_analytics_views_indexes_and_extended_query_filters(tmp_path: Path) -> None:
    db = _sample_db(tmp_path)
    with sqlite3.connect(db) as conn:
        views = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")
        }
        indexes = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")
        }
        catalog_rows = conn.execute("SELECT * FROM v_ledger_catalog").fetchall()
        source_rows = conn.execute("SELECT * FROM v_source_summary").fetchall()
        country_rows = conn.execute("SELECT * FROM v_country_summary").fetchall()
        heat_rows = conn.execute(
            "SELECT geo_code FROM v_industrial_heat_bands"
        ).fetchall()
        grid_rows = conn.execute(
            "SELECT geo_code FROM v_grid_electricity_latest"
        ).fetchall()

    assert {
        "v_ledger_catalog",
        "v_source_summary",
        "v_country_summary",
        "v_industrial_heat_bands",
        "v_grid_electricity_latest",
    } <= views
    assert {
        "idx_records_fidelity_tier",
        "idx_records_geo_stage_period",
        "idx_records_heat_band",
        "idx_chains_geo_code",
        "idx_chains_source_id",
        "idx_chains_second_law_check",
    } <= indexes
    assert len(catalog_rows) >= 15
    assert len(source_rows) == 2
    assert len(country_rows) == 1
    # v_industrial_heat_bands excludes EU27 regional aggregate
    assert [r[0] for r in heat_rows] == ["DEU"]
    assert [r[0] for r in grid_rows] == ["DEU"]

    # Extended query_sqlite filters
    assert len(query_sqlite(db, scope="global_reconciled")) == 1
    assert len(query_sqlite(db, scope="sector_thermal", min_temp_c=100.0)) == 2
    assert (
        len(query_sqlite(db, year=2024, fidelity_tier="F1", stream_type="electricity"))
        == 1
    )
    with pytest.raises(ValueError, match="unknown scope"):
        query_sqlite(db, scope="not_a_scope")

    # HTTP helper & CLI query smoke check
    http_rows = _records_filtered(
        db, {"scope": ["global_reconciled"], "year": ["2024"]}
    )
    assert len(http_rows) == 1
    assert (
        cli_main(
            [
                "query",
                "--db",
                str(db),
                "--scope",
                "global_reconciled",
                "--year",
                "2024",
                "--json",
            ]
        )
        == 0
    )


def test_mcp_discovery_summary_and_no_aggregate_double_counting(tmp_path: Path) -> None:
    db = _sample_db(tmp_path)
    desc = describe_ledger_db(db)
    assert desc["ok"] is True
    assert desc["totals"]["records"] == 3
    assert len(desc["catalog"]) >= 15

    summ = summarize_ledger_db(db, group_by="source_id", scope="global_reconciled")
    assert summ["ok"] is True
    assert summ["count"] == 1
    assert summ["groups"][0]["group_key"] == "SRC-EMBER"

    Client = pytest.importorskip("mcp").Client

    async def _run() -> None:
        server = create_mcp_server(db)
        async with Client(server, raise_exceptions=True) as client:
            d_res = await client.call_tool("describe_ledger", {})
            assert d_res.structured_content["ok"] is True

            s_res = await client.call_tool(
                "summarize_ledger",
                {"group_by": "geo_code", "scope": "global_reconciled"},
            )
            assert s_res.structured_content["ok"] is True
            assert s_res.structured_content["groups"][0]["group_key"] == "DEU"

            # Default find_electrification_opportunities excludes EU27 aggregate
            opp_leaf = await client.call_tool(
                "find_electrification_opportunities", {"max_temp_c": 400.0}
            )
            geos_leaf = {
                r["geo_code"] for r in opp_leaf.structured_content["opportunities"]
            }
            assert geos_leaf == {"DEU"}

            # Explicit geo_code="EU27" still works
            opp_eu = await client.call_tool(
                "find_electrification_opportunities",
                {"max_temp_c": 400.0, "geo_code": "EU27"},
            )
            geos_eu = {
                r["geo_code"] for r in opp_eu.structured_content["opportunities"]
            }
            assert geos_eu == {"EU27"}

    anyio.run(_run)


@pytest.mark.skipif(
    not (RAW_DIR / "xai4heat_scada_2024.zip").exists(),
    reason="XAI4HEAT raw ZIP not present",
)
def test_xai4heat_zip_live_f3_chains() -> None:
    recs = ingest_xai4heat_zip(RAW_DIR / "xai4heat_scada_2024.zip")
    assert len(recs) == 190
    assert all(r.fidelity_tier == "F3" for r in recs)
    _, rep = validate_records(recs, release_mode=True)
    assert rep.ok and rep.warned == 0


@pytest.mark.skipif(
    not (RAW_DIR / "nrel_mfg_thermal_2014.tar.gz").exists(),
    reason="NREL thermal raw tar.gz not present",
)
def test_nrel_thermal_archive_live_ingestion() -> None:
    recs = ingest_nrel_thermal_archive(RAW_DIR / "nrel_mfg_thermal_2014.tar.gz")
    assert len(recs) == 2360
    assert len({r.geo_code for r in recs}) == 51
    assert all(r.stage == "final" and r.evidence_class == "Bounded" for r in recs)
    _, rep = validate_records(recs, release_mode=True)
    assert rep.ok and rep.warned == 0


@pytest.mark.skipif(
    not (RAW_DIR / "doe_itac_database.zip").exists(),
    reason="DOE ITAC raw ZIP not present",
)
def test_doe_itac_filters_placeholder_sentinels_and_future_fy() -> None:
    recs = ingest_doe_itac(RAW_DIR / "doe_itac_database.zip", min_fy=2020, max_fy=2026)
    other_1mmbtu = [
        r for r in recs if r.stream_id == "other_fuels" and r.source_value == 1.0
    ]
    # 261 high-cost (>= $50/MMBtu) 1 MMBtu form sentinels removed; <=5 low-cost lines may remain
    assert len(other_1mmbtu) <= 5
    assert all(not r.period_start.startswith("2026-") for r in recs)


@pytest.mark.skipif(
    not (RAW_DIR / "doe_itac_database.zip").exists(),
    reason="DOE ITAC raw ZIP not present",
)
def test_doe_itac_products_breakdown_and_anomaly_handling() -> None:
    recs = ingest_doe_itac(RAW_DIR / "doe_itac_database.zip", min_fy=2020, max_fy=2026)
    by_id_stream: dict[tuple[str, str], dict] = {}
    for rec in recs:
        params = json.loads(rec.transform_params or "{}")
        by_id_stream[(params["assessment_id"], rec.stream_id or "")] = params

    # Layer 1 PRODUCTS text is preserved without altering NAICS codes.
    assert by_id_stream[("WM0159", "natural_gas")]["products"] == "Fuel Ethanol"
    assert by_id_stream[("BS0152", "natural_gas")]["products"] == "Malt"

    # E3-E12 breakdown preserves named carriers (e.g., E8 coal).
    assert (
        by_id_stream[("UU0202", "other_fuels")]["other_fuel_breakdown"]["E8"]["carrier"]
        == "coal"
    )
    assert (
        by_id_stream[("LT8401", "other_fuels")]["other_fuel_breakdown"]["E8"]["carrier"]
        == "coal"
    )

    # Exact duplicate E11/E12 copies and extreme non-$1 E12 unit errors are filtered out
    # and recorded in filtered_other_fuels for auditability.
    for aid, reason in (
        ("SU0532", "duplicate_of_E2"),
        ("SU0581", "duplicate_of_E2"),
        ("SU0507", "extreme_low_unit_cost"),
        ("UD1092", "extreme_low_unit_cost"),
    ):
        assert (aid, "other_fuels") not in by_id_stream
        filtered = by_id_stream[(aid, "natural_gas")]["filtered_other_fuels"]
        assert any(item["reason"] == reason for item in filtered)

    lt8385_other = by_id_stream[("LT8385", "other_fuels")]
    assert "E4" in lt8385_other["other_fuel_breakdown"]
    assert "E12" not in lt8385_other["other_fuel_breakdown"]
    assert any(
        item["reason"] == "duplicate_of_E4"
        for item in lt8385_other["filtered_other_fuels"]
    )

    # Ambiguous $1 biogas/other-gas sentinels and low-cost NG rows stay verbatim
    # with explicit anomaly metadata rather than being silently deleted.
    assert by_id_stream[("LE0573", "other_fuels")]["anomalies"][0] == {
        "code": "cost_sentinel_1usd",
        "source_column": "E11",
        "carrier": "other_gas",
        "usage_mmbtu": 63329.0,
        "cost_usd": 1.0,
        "naics_wastewater": True,
    }
    assert (
        by_id_stream[("SF0620", "other_fuels")]["anomalies"][0]["naics_wastewater"]
        is True
    )
    for aid in ("CL2110", "CL2111", "CL2112", "GT0996"):
        assert (
            by_id_stream[(aid, "natural_gas")]["anomalies"][0]["code"]
            == "low_unit_cost"
        )


@pytest.mark.skipif(
    not (PUBLISHED_DIR / "exergy_ledger.sqlite").exists()
    or not (PUBLISHED_DIR / "exergy_ledger.parquet").exists(),
    reason="Published SQLite/Parquet not present",
)
def test_published_sqlite_parquet_parity() -> None:
    pyarrow_pq = pytest.importorskip("pyarrow.parquet")
    with sqlite3.connect(PUBLISHED_DIR / "exergy_ledger.sqlite") as conn:
        sql_n = conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
        rec_n = conn.execute("SELECT COUNT(*) FROM v_global_reconciled").fetchone()[0]
        f3_n = conn.execute(
            "SELECT COUNT(*) FROM records WHERE fidelity_tier='F3'"
        ).fetchone()[0]
    tbl = pyarrow_pq.read_table(PUBLISHED_DIR / "exergy_ledger.parquet")
    assert tbl.num_rows == sql_n
    assert sum(tbl.column("is_global_reconciled").to_pylist()) == rec_n
    assert f3_n >= 190
