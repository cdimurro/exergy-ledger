"""Transport and official-SDK bridge for the stdlib-only MCP fallback server.

The fallback must stay importable with nothing but the standard library, yet an
installed mcp client only accepts an mcp.server.Server instance for an
in-memory connection. This module supplies both halves: JSON-RPC framing over
stdio for the CLI, and request handlers that expose the fallback tool registry
through the official server when the SDK is present.
"""

from __future__ import annotations

import json
import sys
from typing import TYPE_CHECKING, Any

from ._mcp_contract import LEGACY_PROTOCOL, supports_structured

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ._mcp_fallback import Server, ToolRegistry


def sdk_server_class() -> type:
    """Return the official mcp.server.Server when installed, else object."""

    try:
        from mcp.server import Server as SdkServer
    except ImportError:
        return object
    return SdkServer


def register_sdk_handlers(server: Any, registry: ToolRegistry) -> None:
    """Expose registry through the official server's tools/list and tools/call."""

    try:
        from mcp import types
    except ImportError:  # pragma: no cover - only reached without the SDK
        return

    from ._mcp_fallback import MCPError, tool_result

    def listed(protocol: str) -> list[Any]:
        return [
            types.Tool.model_validate(entry)
            for entry in registry.list_tools(structured=supports_structured(protocol))
        ]

    def called(protocol: str, name: str, arguments: Any) -> Any:
        try:
            result = registry.call_tool(
                name, arguments, structured=supports_structured(protocol)
            )
        except MCPError as exc:
            result = tool_result(
                {"error": exc.message, "error_code": exc.code}, is_error=True
            )
        return types.CallToolResult.model_validate(result)

    if hasattr(server, "add_request_handler"):

        async def list_tools(context: Any, _params: Any) -> Any:
            return types.ListToolsResult(tools=listed(context.protocol_version))

        async def call_tool(context: Any, params: Any) -> Any:
            return called(context.protocol_version, params.name, params.arguments)

        server.add_request_handler(
            "tools/list", types.PaginatedRequestParams, list_tools
        )
        server.add_request_handler("tools/call", types.CallToolRequestParams, call_tool)
    else:
        # MCP SDK 1.x dispatches these decorators after its own handshake.
        def old_sdk_protocol() -> str:
            client = getattr(server.request_context.session, "client_params", None)
            return getattr(client, "protocolVersion", LEGACY_PROTOCOL)

        @server.list_tools()
        async def old_list_tools() -> list[Any]:
            return listed(old_sdk_protocol())

        @server.call_tool(validate_input=False)
        async def old_call_tool(name: str, arguments: Any) -> Any:
            return called(old_sdk_protocol(), name, arguments)


def _read_content_length(stream: Any, first_line: bytes) -> int:
    from ._mcp_fallback import InvalidParams

    length = 0
    line: bytes | None = first_line
    while line and line not in (b"\r\n", b"\n"):
        text = line.decode("ascii", "replace").strip()
        if not text:
            break
        key, _, value = text.partition(":")
        if key.strip().lower() == "content-length":
            try:
                length = int(value.strip())
            except ValueError as exc:
                raise InvalidParams(f"Invalid Content-Length: {value.strip()}") from exc
        line = stream.readline()
    if length <= 0:
        raise InvalidParams("Missing Content-Length header")
    return length


def serve_stdio(server: Server, stdin: Any = None, stdout: Any = None) -> int:
    """Serve one server over stdio until EOF and return a process exit code."""

    from ._mcp_fallback import InvalidParams

    in_stream = stdin if stdin is not None else sys.stdin.buffer
    out_stream = stdout if stdout is not None else sys.stdout.buffer
    while True:
        line = in_stream.readline()
        if not line:
            return 0
        stripped = line.strip()
        if not stripped:
            continue
        header_framed = stripped.lower().startswith(b"content-length:")
        request_id: Any = None
        try:
            raw = (
                in_stream.read(_read_content_length(in_stream, stripped))
                if header_framed
                else stripped
            )
            message = json.loads(
                raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
            )
            if not isinstance(message, dict):
                raise InvalidParams("JSON-RPC message must be an object")
            request_id = message.get("id")
            response = server.handle_message(message)
        except json.JSONDecodeError as exc:
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Invalid JSON: {exc.msg}"},
            }
        except Exception as exc:
            code = getattr(exc, "code", -32603)
            response = {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": code, "message": str(exc)},
            }
        if response is None:
            continue
        body = json.dumps(response, default=str).encode("utf-8")
        if header_framed:
            out_stream.write(
                f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body
            )
        else:
            out_stream.write(body + b"\n")
        out_stream.flush()
