"""Exercise negotiated Ledger contracts over stdio and the optional SDK."""

from __future__ import annotations

import io
import json
import sqlite3
from contextlib import closing

import pytest
from jsonschema import Draft202012Validator

from exergy_ledger.cli import main as cli_main
from exergy_ledger.mcp_server import create_mcp_server
from exergy_ledger.wedge_report import (
    build_wedge_summary_payload,
    render_wedge_markdown,
)

_TOOL_ARGUMENTS = {
    "resolve_temperature_state": {"energy_mwh": 10},
    "verify_notation": {
        "notation": "1000 MWh_th, fx = 0.21-0.56 [Th = 100-400 C, T0 = 20 C]"
    },
    "convert_energy_units": {"value": 1, "unit": "MWh"},
}


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    root = tmp_path_factory.mktemp("contract")
    assert (
        cli_main(
            [
                "build",
                "--raw-dir",
                str(root / "raw"),
                "--output-dir",
                str(root),
                "--no-excel",
            ]
        )
        == 0
    )
    return root / "exergy_ledger.sqlite"


def _request(request_id, method, **params):
    return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}


def _stdio(server, requests, header_framed=False):
    buf = io.BytesIO()
    for request in requests:
        body = json.dumps(request).encode()
        if header_framed:
            buf.write(f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
        else:
            buf.write(body + b"\n")
    buf.seek(0)
    output = io.BytesIO()
    assert server.run_stdio(buf, output) == 0
    output.seek(0)
    if not header_framed:
        return [json.loads(line) for line in output]
    replies = []
    while header := output.readline():
        assert output.readline() == b"\r\n"
        replies.append(json.loads(output.read(int(header.split(b":")[1]))))
    return replies


@pytest.mark.parametrize(
    ("offered", "negotiated", "structured", "framed"),
    [
        ("2024-11-05", "2024-11-05", False, True),
        ("2025-03-26", "2025-03-26", False, False),
        ("2025-06-18", "2025-06-18", True, False),
        ("2025-11-25", "2025-11-25", True, False),
        ("2099-01-01", "2025-11-25", True, False),
    ],
)
def test_stdio_protocol_contract(db, offered, negotiated, structured, framed):
    server = create_mcp_server(db)
    replies = _stdio(
        server,
        [
            _request(1, "initialize", protocolVersion=offered),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            _request(2, "ping"),
            _request(3, "tools/list"),
            _request(4, "tools/call", name="list_sources"),
        ],
        header_framed=framed,
    )
    init, ping, listing, call = (reply["result"] for reply in replies)
    assert init["protocolVersion"] == negotiated
    assert init["serverInfo"] == {"name": "exergy-ledger", "version": "0.5.1"}
    assert ping == {}
    assert len(listing["tools"]) == 18
    assert all(("outputSchema" in entry) == structured for entry in listing["tools"])
    for entry in listing["tools"]:
        assert entry["annotations"] == {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        }
    payload = json.loads(call["content"][0]["text"])
    assert payload["database_status"] == "caller_supplied"
    assert payload["dataset_version"] is None
    if structured:
        assert call["structuredContent"] == payload
    else:
        assert "structuredContent" not in call


@pytest.mark.parametrize("protocol", ["2024-11-05", "2025-11-25"])
def test_query_ledger_exact_record_lookup(db, protocol):
    with closing(sqlite3.connect(db)) as conn:
        record_id, source_id, energy_mwh = conn.execute(
            "SELECT record_id, source_id, energy_mwh FROM records "
            "WHERE data_quality_flag = 'reference_calculation' AND energy_mwh > 0 "
            "ORDER BY record_id LIMIT 1"
        ).fetchone()
    requests = [
        _request(1, "initialize", protocolVersion=protocol),
        _request(2, "tools/list"),
    ]
    for request_id, arguments in enumerate(
        [
            {"record_id": record_id, "include_reference": True},
            {"record_id": record_id, "source_id": source_id, "include_reference": True},
            {"record_id": record_id},
            {"record_id": record_id, "source_id": "other", "include_reference": True},
            {"record_id": record_id[:-1] + "%", "include_reference": True},
            {"record_id": "", "include_reference": True},
        ],
        start=3,
    ):
        requests.append(
            _request(request_id, "tools/call", name="query_ledger", arguments=arguments)
        )
    _, listing, *calls = _stdio(
        create_mcp_server(db), requests, header_framed=protocol == "2024-11-05"
    )
    tool = next(
        item for item in listing["result"]["tools"] if item["name"] == "query_ledger"
    )
    assert "source_id" in tool["description"]
    schema = tool["inputSchema"]
    assert "record_id" in schema["properties"]
    assert "record_id" not in schema.get("required", [])
    Draft202012Validator(schema).validate({"record_id": record_id})
    payloads = []
    for reply in calls:
        result = reply["result"]
        assert not result["isError"]
        payload = json.loads(result["content"][0]["text"])
        if protocol == "2025-11-25":
            assert result["structuredContent"] == payload
            Draft202012Validator(tool["outputSchema"]).validate(payload)
        payloads.append(payload)
    assert payloads[0] == payloads[1]
    assert payloads[0]["count"] == 1
    (record,) = payloads[0]["records"]
    assert record["record_id"] == record_id
    assert record["energy_mwh"] == energy_mwh
    assert record["data_quality_flag"] == "reference_calculation"
    assert payloads[2:] == [{"ok": True, "count": 0, "records": []}] * 4


@pytest.mark.parametrize("include_companion", [False, True])
def test_published_schemas_match_every_successful_tool_fixture(db, include_companion):
    server = create_mcp_server(db, include_companion=include_companion)
    server.dispatch("initialize", {"protocolVersion": "2025-11-25"})
    listed = server.dispatch("tools/list", {})["tools"]
    assert len(listed) == (22 if include_companion else 18)
    for entry in listed:
        name = entry["name"]
        arguments = _TOOL_ARGUMENTS.get(name, {})
        Draft202012Validator.check_schema(entry["inputSchema"])
        Draft202012Validator(entry["inputSchema"]).validate(arguments)
        schema = entry["outputSchema"]
        Draft202012Validator.check_schema(schema)
        result = server.dispatch("tools/call", {"name": name, "arguments": arguments})
        assert not result["isError"], (name, result["content"])
        assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
        Draft202012Validator(schema).validate(result["structuredContent"])


def test_protocol_errors_keep_recovery_and_domain_unknown(db):
    server = create_mcp_server(db)
    replies = _stdio(
        server,
        [
            _request(1, "initialize", protocolVersion="2025-11-25"),
            _request(2, "tools/call", name="query_ledger", arguments={"typo": 1}),
            _request(
                3, "tools/call", name="summarize_ledger", arguments={"scope": "typo"}
            ),
            _request(
                4,
                "tools/call",
                name="resolve_temperature_state",
                arguments={"energy_mwh": 1000},
            ),
        ],
    )
    assert replies[1]["error"]["code"] == -32602
    failure = replies[2]["result"]
    assert failure["isError"] is True
    assert "structuredContent" not in failure
    problem = json.loads(failure["content"][0]["text"])
    assert problem["error_code"] == "invalid_arguments"
    assert "global_reconciled" in problem["error"]
    unknown = replies[3]["result"]
    assert unknown["isError"] is False
    assert unknown["structuredContent"]["fidelity_tier"] == "F0"
    assert unknown["structuredContent"]["accessible_exergy_mwh"] is None


def test_screen_and_sql_view_report_carnot_ceiling_not_reciprocal_of_sensible_fx(
    db, tmp_path
):
    path = tmp_path / "local.sqlite"
    with closing(sqlite3.connect(db)) as base, closing(sqlite3.connect(path)) as conn:
        base.backup(conn)
        row = conn.execute(
            "SELECT record_id FROM records WHERE stage = 'useful' AND stream_type = 'heat' LIMIT 1"
        ).fetchone()[0]
        conn.execute(
            """UPDATE records SET source_c = 80, source_c_min = NULL, source_c_max = NULL,
               return_c = 55, sink_c = 20, fx = 0.13905, fx_high_open = 0,
               geo_code = 'FIXTURE', data_quality_flag = 'ok' WHERE record_id = ?""",
            (row,),
        )
        conn.execute(
            "UPDATE record_scope SET scope_level = 'sector_thermal', is_geo_aggregate = 0 WHERE record_id = ?",
            (row,),
        )
        conn.commit()
        expected = round(353.15 / 60, 2)
        server = create_mcp_server(path)
        payload, failed = server.registry.invoke(
            "find_electrification_opportunities", {"geo_code": "FIXTURE"}
        )
        assert not failed
        result = payload["opportunities"][0]
        assert result["carnot_heating_cop_ceiling_at_upper_temp"] == expected
        assert result["carnot_hot_reservoir_c"] == 80
        assert result["carnot_cold_reservoir_c"] == 20
        assert result["carnot_heating_cop_ceiling_at_upper_temp"] != round(
            1 / result["fx"], 2
        )
        assert "carnot_cop_floor_at_upper_temp" not in result
        assert "Not a lower bound" in payload["carnot_heating_cop_basis"]
        sql = "SELECT carnot_heating_cop_ceiling_at_upper_temp FROM v_industrial_heat_bands WHERE geo_code = 'FIXTURE'"
        assert conn.execute(sql).fetchone() == (expected,)
        conn.execute("UPDATE records SET fx_high_open = 1 WHERE record_id = ?", (row,))
        conn.commit()
        assert conn.execute(sql).fetchone() == (None,)
    report = render_wedge_markdown(build_wedge_summary_payload([]))
    assert "Modeled COP range" in report
    assert "reversible heating COP ceiling" in report
    assert "not a minimum" in report


@pytest.mark.anyio
async def test_sdk_exposes_same_schema_and_payload(db):
    import mcp

    async with mcp.Client(create_mcp_server(db), raise_exceptions=True) as client:
        listed = await client.list_tools()
        tool = next(
            tool for tool in listed.tools if tool.name == "resolve_temperature_state"
        )
        result = await client.call_tool(tool.name, _TOOL_ARGUMENTS[tool.name])
        assert result.structured_content == json.loads(result.content[0].text)
        Draft202012Validator(tool.output_schema).validate(result.structured_content)
