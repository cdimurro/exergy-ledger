"""Tests for static web bundle export and read-only HTTP / Google Sheets API."""

from __future__ import annotations

import csv
import io
import json
import threading
import urllib.request
from pathlib import Path
from urllib.parse import quote

import pytest

from exergy_ledger.http_api import create_http_server, handle_api_request
from exergy_ledger.models import RECORD_COLUMNS
from exergy_ledger.pipeline import PipelineConfig, run_build
from exergy_ledger.web_export import EXPLORER_RECORD_COLUMNS, export_web_bundle

REPO_ROOT = Path(__file__).resolve().parents[1]
PUBLISHED_DB = REPO_ROOT / "data" / "published" / "exergy_ledger.sqlite"
PUBLISHED_PARQUET = REPO_ROOT / "data" / "published" / "exergy_ledger.parquet"
WEB_DIR = REPO_ROOT / "web"


@pytest.fixture(scope="module")
def db_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if PUBLISHED_DB.exists():
        return PUBLISHED_DB
    tmp = tmp_path_factory.mktemp("ci_web_pub")
    res = run_build(
        PipelineConfig(
            raw_dir=tmp / "empty_raw",
            output_dir=tmp / "out",
            export_excel=False,
        )
    )
    return Path(res.artifacts["sqlite"])


def test_export_web_bundle_and_parquet_copy(db_path: Path, tmp_path: Path) -> None:
    parquet_src = db_path.with_suffix(".parquet")
    out_web = tmp_path / "web"
    bundle = export_web_bundle(
        db_path,
        out_web,
        parquet_path=parquet_src if parquet_src.exists() else None,
        max_table_rows=200,
    )

    bundle_file = out_web / "data" / "explorer_bundle.json"
    assert bundle_file.exists()
    loaded = json.loads(bundle_file.read_text(encoding="utf-8"))
    assert loaded["meta"]["spec_version"] == "0.2"
    assert loaded["meta"]["canonical_t0_c"] == 20.0
    assert loaded["meta"]["total_records"] > 0
    assert loaded["meta"]["total_chains"] > 0
    assert len(loaded["meta"]["sources"]) >= 1

    facets = loaded["meta"]["facets"]
    for key in (
        "geo_code",
        "sector_code",
        "stage",
        "fidelity_tier",
        "evidence_class",
        "source_id",
    ):
        assert key in facets and len(facets[key]) > 0

    if len(loaded["summary_by_geo"]) > 0:
        first_geo = loaded["summary_by_geo"][0]
        for key in (
            "geo_code",
            "total_energy_mwh",
            "known_exergy_low_mwh",
            "known_exergy_high_mwh",
            "f0_blind_energy_mwh",
            "record_count",
        ):
            assert key in first_geo

    ref_ids = {c["chain_id"] for c in loaded["reference_chains"]}
    assert "REF-HP-ISO-80C" in ref_ids
    assert "REF-GAS-BOILER-80C" in ref_ids

    assert 0 < len(loaded["records"]) <= 200
    assert set(EXPLORER_RECORD_COLUMNS).issubset(loaded["records"][0].keys())
    assert loaded["records"][0]["source_id"] == "SRC-REF-PHYSICS"
    assert bundle["meta"]["total_records"] == loaded["meta"]["total_records"]

    if parquet_src.exists():
        assert loaded["meta"]["parquet_available"] is True
        assert (out_web / "data" / "exergy_ledger.parquet").exists()


def test_api_endpoints_in_process(db_path: Path, tmp_path: Path) -> None:
    # Prepare a temp web_dir with static assets + exported data so parquet range test works.
    parquet_src = db_path.with_suffix(".parquet")
    test_web = tmp_path / "web"
    test_web.mkdir()
    for name in ("index.html", "styles.css", "app.js"):
        (test_web / name).write_text(
            (WEB_DIR / name).read_text(encoding="utf-8"), encoding="utf-8"
        )
    export_web_bundle(
        db_path,
        test_web,
        parquet_path=parquet_src if parquet_src.exists() else None,
        max_table_rows=50,
    )

    # 1. Health
    status, headers, body = handle_api_request(
        "GET", "/api/v1/health", db_path=db_path, web_dir=test_web
    )
    assert status == 200
    assert headers["Access-Control-Allow-Origin"] == "*"
    health = json.loads(body)
    assert health["ok"] is True
    assert health["spec_version"] == "0.2"
    assert health["db_available"] is True
    assert health["record_count"] > 0

    # 2. CORS preflight & method guard
    opt_status, opt_headers, _ = handle_api_request(
        "OPTIONS", "/api/v1/records", db_path=db_path, web_dir=test_web
    )
    assert opt_status == 204
    assert opt_headers["Access-Control-Allow-Origin"] == "*"

    bad_method, _, _ = handle_api_request(
        "POST", "/api/v1/health", db_path=db_path, web_dir=test_web
    )
    assert bad_method == 405

    # 3. Sources
    status, _, body = handle_api_request(
        "GET", "/api/v1/sources", db_path=db_path, web_dir=test_web
    )
    assert status == 200
    sources_payload = json.loads(body)
    assert sources_payload["count"] >= 4
    assert any(
        s["source_id"] == "SRC-REF-PHYSICS" and s["record_count"] > 0
        for s in sources_payload["sources"]
    )

    # 4. Records with filters
    status, _, body = handle_api_request(
        "GET",
        "/api/v1/records?source=SRC-REF-PHYSICS&stage=useful&limit=10",
        db_path=db_path,
        web_dir=test_web,
    )
    assert status == 200
    recs = json.loads(body)
    assert recs["count"] > 0
    assert all(r["stage"] == "useful" for r in recs["records"])

    # 5. Chains
    status, _, body = handle_api_request(
        "GET",
        "/api/v1/chains?chain_id=REF-HP-ISO-80C",
        db_path=db_path,
        web_dir=test_web,
    )
    assert status == 200
    chains = json.loads(body)
    assert chains["count"] == 1
    assert chains["chains"][0]["chain_id"] == "REF-HP-ISO-80C"

    # 6. Recompute T0
    status, _, body = handle_api_request(
        "GET",
        "/api/v1/recompute?sink_c=25.0&source=SRC-REF-PHYSICS&stage=useful&limit=5",
        db_path=db_path,
        web_dir=test_web,
    )
    assert status == 200
    recomp = json.loads(body)
    assert recomp["sink_c"] == 25.0
    assert recomp["count"] > 0
    hp_row = next(
        (r for r in recomp["records"] if r["chain_id"] == "REF-HP-ISO-80C"), None
    )
    if hp_row is not None:
        expected_fx = 1.0 - (25.0 + 273.15) / (80.0 + 273.15)
        assert hp_row["fx"] == pytest.approx(expected_fx, abs=1e-6)

    # 7. Verify notation (valid, mismatch, missing param)
    valid_q = quote("3 MWh_th, fx = 0.170 [Th = 80 C, T0 = 20 C]")
    status, _, body = handle_api_request(
        "GET",
        f"/api/v1/verify-notation?notation={valid_q}",
        db_path=db_path,
        web_dir=test_web,
    )
    assert status == 200
    assert json.loads(body)["ok"] is True

    bad_q = quote("3 MWh_th, fx = 0.990 [Th = 80 C, T0 = 20 C]")
    status, _, body = handle_api_request(
        "GET",
        f"/api/v1/verify-notation?notation={bad_q}",
        db_path=db_path,
        web_dir=test_web,
    )
    assert status == 200
    assert json.loads(body)["ok"] is False

    status, _, _ = handle_api_request(
        "GET", "/api/v1/verify-notation", db_path=db_path, web_dir=test_web
    )
    assert status == 400

    # 8. Export CSV (Google Sheets IMPORTDATA target)
    status, headers, body = handle_api_request(
        "GET",
        "/api/v1/export.csv?source=SRC-REF-PHYSICS&limit=5",
        db_path=db_path,
        web_dir=test_web,
    )
    assert status == 200
    assert headers["Content-Type"] == "text/csv; charset=utf-8"
    assert headers["Access-Control-Allow-Origin"] == "*"
    rows = list(csv.DictReader(io.StringIO(body.decode("utf-8"))))
    assert len(rows) == 5
    assert list(rows[0].keys()) == list(RECORD_COLUMNS)

    # 9. Optional lazy analytics endpoints return 501 or 200 cleanly
    for opt_path in (
        "/api/v1/electrification-wedge?max_temp_c=400&limit=5",
        "/api/v1/blindness-index?limit=5",
        "/api/v1/symbiosis?max_distance_km=15",
    ):
        st, _, b = handle_api_request(
            "GET", opt_path, db_path=db_path, web_dir=test_web
        )
        assert st in (200, 501)
        assert isinstance(json.loads(b), dict)

    # 10. Unknown API route -> 404
    status, _, _ = handle_api_request(
        "GET", "/api/v1/does-not-exist", db_path=db_path, web_dir=test_web
    )
    assert status == 404

    # 11. Static files, MIME types, range requests, and 404
    status, headers, body = handle_api_request(
        "GET", "/", db_path=db_path, web_dir=test_web
    )
    assert status == 200
    assert "text/html" in headers["Content-Type"]
    assert b"Exergy Ledger Explorer" in body

    status, headers, body = handle_api_request(
        "GET", "/app.js", db_path=db_path, web_dir=test_web
    )
    assert status == 200
    assert "javascript" in headers["Content-Type"]

    if db_path.with_suffix(".parquet").exists():
        status, headers, body = handle_api_request(
            "GET",
            "/data/exergy_ledger.parquet",
            db_path=db_path,
            web_dir=test_web,
            range_header="bytes=0-15",
        )
        assert status == 206
        assert headers["Content-Type"] == "application/octet-stream"
        assert headers["Accept-Ranges"] == "bytes"
        assert len(body) == 16

    status, _, _ = handle_api_request(
        "GET", "/no-such-file.txt", db_path=db_path, web_dir=test_web
    )
    assert status == 404


def test_live_loopback_http_server(db_path: Path) -> None:
    server = create_http_server(db_path, WEB_DIR, host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/v1/health", timeout=5
        ) as resp:
            assert resp.status == 200
            assert resp.headers.get("Access-Control-Allow-Origin") == "*"
            payload = json.loads(resp.read().decode("utf-8"))
            assert payload["ok"] is True
            assert payload["record_count"] > 0

        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/v1/export.csv?source=SRC-REF-PHYSICS&limit=3",
            timeout=5,
        ) as resp:
            assert resp.status == 200
            assert "text/csv" in resp.headers.get("Content-Type", "")
            text = resp.read().decode("utf-8")
            rows = list(csv.DictReader(io.StringIO(text)))
            assert len(rows) == 3
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
