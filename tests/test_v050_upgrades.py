"""Tests for exergy-ledger 0.5.0 speed, seasonal T0, reference benchmarks, and plant overlays."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import time
from pathlib import Path

from exergy_ledger import (
    CLIMATE_PROFILES,
    LedgerRecord,
    __version__,
    compute_quality,
    evaluate_seasonal_t0_sweep,
    list_reference_domain_benchmarks,
    load_plant_overlay_records,
    summarize_plant_overlay,
)


def test_version_and_fast_stdio_server_startup() -> None:
    assert __version__ == "0.5.3"
    t0 = time.perf_counter()
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "from exergy_ledger.mcp_server import create_mcp_server; "
            "s = create_mcp_server(use_sdk=False); "
            "print(len(s.tool_names()))",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert int(proc.stdout.strip()) == 18
    assert elapsed_ms < 1000.0


def test_seasonal_t0_climate_sweep() -> None:
    rec = compute_quality(
        LedgerRecord(
            record_id="TEST-HEAT-1",
            chain_id="TEST-CHAIN-1",
            stage="final",
            geo_code="REF",
            sector_code="industry",
            end_use="process_heat",
            period_start="2025-01-01",
            period_end="2025-12-31",
            stream_type="thermal",
            carrier="heat",
            energy_value=100.0,
            energy_unit="MWh",
            energy_mwh=100.0,
            source_c=90.0,
            sink_c=20.0,
            temperature_basis="measured",
            exergy_method_id="thermal.carnot.constant_temperature.v1",
            fidelity_tier="F2",
            source_id="SRC-REF-PHYSICS",
            data_quality_flag="reference_calculation",
        )
    )
    sweep = evaluate_seasonal_t0_sweep([rec], climate_profile="continental_summer")
    assert sweep["climate_profile"] == "continental_summer"
    assert set(CLIMATE_PROFILES) >= {"nordic_winter", "temperate_annual", "arid_desert"}
    assert sweep["seasons"]["winter"]["mean_fx"] > sweep["seasons"]["summer"]["mean_fx"]


def test_reference_domain_benchmarks_strictly_labeled_ref() -> None:
    benches = list_reference_domain_benchmarks(sink_c=20.0)
    domains = {b["domain"] for b in benches}
    assert {
        "data_center",
        "hydrogen",
        "solar_pv",
        "energy_storage",
        "synthetic_bio_fuels",
        "industrial_process",
    } <= domains
    for b in benches:
        assert b["source_id"] == "SRC-REF-PHYSICS"
        assert b["geo_code"] == "REF"
        assert b["data_quality_flag"] == "reference_calculation"
        assert b["fx"] > 0.0


def test_ephemeral_plant_overlay_csv_and_json(tmp_path: Path) -> None:
    csv_path = tmp_path / "plant.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=[
                "stream_name",
                "carrier",
                "energy_mwh",
                "source_c",
                "return_c",
                "sector",
            ],
        )
        w.writeheader()
        w.writerow(
            {
                "stream_name": "pasteurizer",
                "carrier": "heat",
                "energy_mwh": "500",
                "source_c": "85",
                "return_c": "55",
                "sector": "food",
            }
        )
        w.writerow(
            {
                "stream_name": "unmetered_boiler",
                "carrier": "heat",
                "energy_mwh": "250",
                "source_c": "",
                "return_c": "",
                "sector": "food",
            }
        )
    summary = summarize_plant_overlay(csv_path)
    assert summary["stream_count"] == 2
    assert summary["f0_blind_streams"] == 1
    assert summary["f0_blind_energy_mwh"] == 250.0
    assert len(summary["heat_pump_electrification_candidates"]) == 1
    assert summary["streams"][0]["fidelity_tier"] == "F3"
    assert summary["streams"][1]["fidelity_tier"] == "F0"
    assert summary["streams"][1]["fx"] is None

    json_path = tmp_path / "plant.json"
    json_path.write_text(
        json.dumps(
            [
                {
                    "stream_name": "boiler",
                    "carrier": "heat",
                    "energy_mwh": 100,
                    "source_c": 140,
                }
            ]
        ),
        encoding="utf-8",
    )
    recs = load_plant_overlay_records(json_path)
    assert len(recs) == 1
    assert recs[0].fidelity_tier == "F2"
    assert recs[0].fx is not None and 0.25 < recs[0].fx < 0.35
