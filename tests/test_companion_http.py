"""Public read-only companion HTTP endpoints, with and without companion tables."""

from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path

from exergy_ledger.companion_models import PriceSnapshotRecord, ProjectCostRecord
from exergy_ledger.companion_storage import write_companion_tables
from exergy_ledger.http_api import create_http_server, handle_api_request

ROUTES = (
    "/api/v1/prices",
    "/api/v1/services",
    "/api/v1/equipment",
    "/api/v1/projects-public",
)


def _price(price_id: str, geo: str, redistributable: str) -> PriceSnapshotRecord:
    return PriceSnapshotRecord(
        price_id=price_id,
        geo_code=geo,
        carrier="electricity",
        original_unit="USD/kWh",
        original_price=0.105,
        price_per_input_mwh=105.0,
        effective_start="2024-01-01",
        source_id="SRC-DOE-ITAC",
        license="US-Gov-Public-Domain",
        redistributable=redistributable,
    )


def _get(db: Path, path: str) -> tuple[int, dict[str, str], object]:
    status, headers, body = handle_api_request(
        "GET", path, db_path=db, web_dir=db.parent
    )
    return status, headers, json.loads(body)


def test_companion_routes_without_tables(tmp_path: Path) -> None:
    db = tmp_path / "missing.sqlite"
    for route in ROUTES:
        status, headers, payload = _get(db, route)
        assert status == 200
        assert headers["Access-Control-Allow-Origin"] == "*"
        assert payload == {"count": 0, "items": []}


def test_companion_routes_with_tables(tmp_path: Path) -> None:
    db = tmp_path / "ledger.sqlite"
    write_companion_tables(
        db,
        prices=[_price("P-CA-OK", "US-CA", "Y"), _price("P-CA-NO", "US-CA", "N")],
        projects=[
            ProjectCostRecord(
                project_id="PRJ-1",
                geo_code="US-CA",
                measure_code="2.4321",
                fy=2022,
                capex_usd=15000.0,
                source_id="SRC-DOE-ITAC",
                license="US-Gov-Public-Domain",
                redistributable="Y",
            )
        ],
    )
    status, _, payload = _get(db, "/api/v1/prices")
    assert status == 200
    # Only the redistributable row is ever served publicly.
    assert payload["count"] == 1
    assert [r["price_id"] for r in payload["items"]] == ["P-CA-OK"]

    _, _, filtered = _get(db, "/api/v1/prices?geo=US-CA&carrier=electricity")
    assert filtered["count"] == 1
    _, _, empty = _get(db, "/api/v1/prices?geo=US-AK")
    assert empty == {"count": 0, "items": []}

    _, _, projects = _get(db, "/api/v1/projects-public")
    assert projects["count"] == 1 and projects["items"][0]["project_id"] == "PRJ-1"

    for route in ("/api/v1/services", "/api/v1/equipment"):
        _, _, payload = _get(db, route)
        assert payload == {"count": 0, "items": []}


def test_public_api_is_read_only(tmp_path: Path) -> None:
    db = tmp_path / "ledger.sqlite"
    for verb in ("POST", "DELETE", "PUT", "PATCH"):
        status, _, body = handle_api_request(
            verb, "/api/v1/prices", db_path=db, web_dir=tmp_path
        )
        assert status == 405
        assert json.loads(body)["ok"] is False

    status, headers, _ = handle_api_request(
        "OPTIONS", "/api/v1/prices", db_path=db, web_dir=tmp_path
    )
    assert status == 204
    assert headers["Access-Control-Allow-Methods"] == "GET, HEAD, OPTIONS"
    assert "POST" not in headers["Access-Control-Allow-Methods"]

    # Removed tenant-scoped project routes are simply unknown now.
    status, _, _ = handle_api_request(
        "GET", "/api/v1/projects/abc", db_path=db, web_dir=tmp_path
    )
    assert status == 404


def test_health_has_no_private_fields(tmp_path: Path) -> None:
    _, _, health = _get(tmp_path / "missing.sqlite", "/api/v1/health")
    assert health["ok"] is True
    assert health["db_available"] is False
    assert "private_enabled" not in health


def test_live_companion_endpoints(tmp_path: Path) -> None:
    db = tmp_path / "ledger.sqlite"
    write_companion_tables(db, prices=[_price("P-CA-OK", "US-CA", "Y")])
    server = create_http_server(db, tmp_path, host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/v1/prices", timeout=5
        ) as resp:
            assert resp.status == 200
            payload = json.loads(resp.read().decode("utf-8"))
        assert payload["count"] == 1
        assert payload["items"][0]["price_id"] == "P-CA-OK"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
