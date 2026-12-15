"""In-memory MCP transport and unit-conversion checks."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from exergy_ledger._mcp_fallback import (
    InvalidParams,
    Server,
    ToolNotFound,
    schema_for,
    serve_stdio,
)
from exergy_ledger.cli import main as cli_main
from exergy_ledger.mcp_server import create_mcp_server
from exergy_ledger.units_adapter import (
    MWH_PER_BTU_IT,
    MWH_PER_US_THERM,
    convert_energy_unit,
)

EXACT = 1e-6


def test_unit_constants_match_kernel_definitions():
    assert MWH_PER_US_THERM == pytest.approx(105_480_400.0 / 3.6e9, abs=1e-15)
    assert MWH_PER_BTU_IT == pytest.approx(1055.05585262 / 3.6e9, abs=1e-18)


@pytest.mark.parametrize(
    ("unit", "expected"),
    [
        ("therm", 0.029300111),
        ("US_therm", 0.029300111),
        ("MMBtu_IT", 0.293071070),
        ("Btu_IT", 2.93071070e-7),
        ("kWh", 0.001),
        ("MWh", 1.0),
        ("GWh", 1000.0),
        ("GJ", 1.0 / 3.6),
        ("MJ", 1.0 / 3600.0),
        ("Wh", 1e-6),
        ("dekatherm", 0.293001111),
        ("trh", 0.003516852842),
    ],
)
def test_val_01_1_energy_units(unit: str, expected: float):
    result = convert_energy_unit(1.0, unit)
    assert result["ok"] is True
    assert result["value"] == pytest.approx(expected, abs=EXACT)


@pytest.mark.parametrize("unit", ["scf", "mcf", "gallons", "kg", "tonne", "bbl"])
def test_val_01_1_volume_without_heat_content_is_withheld(unit: str):
    result = convert_energy_unit(10.0, unit)
    assert result["ok"] is False
    assert result["status"] == "missing_evidence"
    assert result["missing_field"] == "heat_content"
    assert result["reason"] == "Need heat content"
    assert "value" not in result


def test_val_01_1_volume_with_declared_heat_content_converts():
    result = convert_energy_unit(1.0, "mcf", heat_content_mmbtu_per_unit=1.036)
    assert result["ok"] is True
    assert result["value"] == pytest.approx(1.036 * 0.2930710701722222, abs=EXACT)


def test_val_01_2_hhv_lhv_mismatch_requires_evidence():
    result = convert_energy_unit(1.0, "MMBtu", price_basis="HHV", target_basis="LHV")
    assert result["ok"] is False
    assert result["status"] == "missing_evidence"
    assert result["missing_field"] == "hhv_to_lhv_ratio"
    converted = convert_energy_unit(
        1.0, "MMBtu", price_basis="HHV", target_basis="LHV", hhv_to_lhv_ratio=1.11
    )
    assert converted["ok"] is True
    assert converted["value"] == pytest.approx(0.2930710701722222 / 1.11, abs=EXACT)


def test_val_01_2_unsupported_unit_is_reported():
    result = convert_energy_unit(1.0, "furlong")
    assert result["ok"] is False
    assert result["status"] == "unsupported_unit"


def test_mcp_fallback_schema_and_registry():
    server = Server("unit-test", instructions="hello")

    @server.tool()
    def echo(value: str, count: int = 2) -> dict:
        """Echo one value."""
        return {"value": value, "count": count}

    assert server.tool_names() == ["echo"]
    schema = schema_for(echo)
    assert schema["required"] == ["value"]
    assert schema["properties"]["count"]["default"] == 2
    assert schema["additionalProperties"] is False
    with pytest.raises(InvalidParams):
        server.registry.invoke("echo", {"unknown": 1})
    with pytest.raises(ToolNotFound):
        server.registry.invoke("missing", {})
    payload, is_error = server.registry.invoke("echo", {"value": "a"})
    assert (payload, is_error) == ({"value": "a", "count": 2}, False)
    with pytest.raises(ValueError):
        server.add_tool("echo", echo)

    init = server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert init["result"]["serverInfo"]["name"] == "unit-test"
    assert init["result"]["instructions"] == "hello"
    assert (
        server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
        is None
    )
    assert (
        server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"]
        == {}
    )
    missing = server.handle_message({"jsonrpc": "2.0", "id": 3, "method": "nope"})
    assert missing["error"]["code"] == -32601


def test_mcp_fallback_stdio_round_trip():
    server = Server("stdio-test")
    server.add_tool("ping_tool", lambda: {"ok": True})
    stdin = io.BytesIO(b'{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}\n')
    stdout = io.BytesIO()
    assert serve_stdio(server, stdin, stdout) == 0
    reply = json.loads(stdout.getvalue().decode("utf-8").strip())
    assert reply["result"]["tools"][0]["name"] == "ping_tool"


@pytest.mark.anyio
async def test_mcp_client_connects_in_memory_without_errors(tmp_path: Path):
    import mcp

    out_dir = tmp_path / "pub"
    assert (
        cli_main(
            [
                "build",
                "--raw-dir",
                str(tmp_path / "raw"),
                "--output-dir",
                str(out_dir),
                "--no-excel",
            ]
        )
        == 0
    )
    server = create_mcp_server(db_path=out_dir / "exergy_ledger.sqlite")
    async with mcp.Client(server, raise_exceptions=True) as client:
        listed = await client.list_tools()
        names = {tool.name for tool in listed.tools}
        assert len(names) == 18
        assert {
            "resolve_temperature_state",
            "describe_ledger",
            "summarize_ledger",
            "query_material_circularity",
            "query_biosphere_restoration",
            "query_exergy_mismatch",
            "evaluate_accounting_case",
        } <= names
        result = await client.call_tool(
            "resolve_temperature_state",
            {"process_key": "pasteurization", "energy_mwh": 10.0},
        )
        assert result.structured_content["ok"] is True
        bad = await client.call_tool("query_ledger", {"limit": 5})
        assert bad.structured_content["ok"] is True
        mat = await client.call_tool("query_material_circularity", {"limit": 5})
        assert mat.structured_content["ok"] is True
        assert mat.structured_content["streams"]
        bio = await client.call_tool("query_biosphere_restoration", {"limit": 5})
        assert bio.structured_content["ok"] is True
        assert bio.structured_content["stocks"]


def test_cli_mcp_subcommand_and_server_json(monkeypatch, tmp_path: Path):
    from exergy_ledger import __version__, mcp_server

    captured: dict[str, object] = {}

    def _fake_mcp_main(argv=None):
        captured["argv"] = list(argv or [])
        return 0

    monkeypatch.setattr(mcp_server, "main", _fake_mcp_main)
    rc = cli_main(["mcp", "--db", str(tmp_path / "x.sqlite"), "--no-auto-download"])
    assert rc == 0
    assert captured["argv"] == [
        "--db",
        str(tmp_path / "x.sqlite"),
        "--no-auto-download",
    ]

    manifest = json.loads(
        (Path(__file__).resolve().parents[1] / "server.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["version"] == __version__
    pkg = manifest["packages"][0]
    assert pkg["version"] == __version__
    assert pkg["runtimeHint"] == "uvx"
    assert pkg["packageArguments"][0]["value"] == "mcp"
