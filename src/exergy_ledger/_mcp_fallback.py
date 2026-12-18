"""Ledger JSON-RPC MCP registry and stdlib stdio server.

The same registry supplies the optional official SDK adapter.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Mapping

from ._mcp_contract import LEGACY_PROTOCOL, SUPPORTED_PROTOCOLS, supports_structured
from ._mcp_schema import schema_for
from ._mcp_transport import register_sdk_handlers, sdk_server_class, serve_stdio

__all__ = [
    "MCPError",
    "InvalidParams",
    "MethodNotFound",
    "ToolNotFound",
    "PROTOCOL_VERSION",
    "Server",
    "ToolRegistry",
    "ToolSpec",
    "schema_for",
    "tool_result",
]

PROTOCOL_VERSION = SUPPORTED_PROTOCOLS[-1]


class MCPError(Exception):
    """A JSON-RPC error with a stable numeric code."""

    code = -32603

    def __init__(self, message: str, *, code: int | None = None) -> None:
        super().__init__(str(message))
        self.message = str(message)
        if code is not None:
            self.code = code


class InvalidParams(MCPError):
    code = -32602


class MethodNotFound(MCPError):
    code = -32601


class ToolNotFound(MethodNotFound):
    def __init__(self, name: Any) -> None:
        super().__init__(f"Unknown tool '{name}'")


def tool_result(
    payload: Any, *, is_error: bool = False, structured: bool = False
) -> dict[str, Any]:
    try:
        text = json.dumps(
            payload, indent=None if is_error else 2, default=str, allow_nan=False
        )
    except (TypeError, ValueError):
        text = json.dumps(
            {
                "error": "Tool returned a result that cannot be encoded as strict JSON.",
                "error_code": "invalid_tool_output",
            }
        )
        is_error = True
    result = {"content": [{"type": "text", "text": text}], "isError": bool(is_error)}
    if structured and not is_error:
        result["structuredContent"] = json.loads(text)
    return result


class ToolSpec:
    __slots__ = (
        "name",
        "description",
        "input_schema",
        "handler",
        "annotations",
        "output_schema",
    )

    def __init__(
        self,
        name: str,
        handler: Callable[..., Any],
        *,
        description: str | None = None,
        input_schema: Mapping[str, Any] | None = None,
        annotations: Mapping[str, Any] | None = None,
        output_schema: Mapping[str, Any] | None = None,
    ) -> None:
        self.name = name
        self.handler = handler
        doc = (getattr(handler, "__doc__", "") or "").strip()
        self.description = description or (doc.splitlines()[0].strip() if doc else name)
        self.input_schema = dict(input_schema) if input_schema else schema_for(handler)
        self.annotations = dict(annotations) if annotations else None
        self.output_schema = dict(output_schema) if output_schema else None

    def as_dict(self, *, structured: bool = False) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }
        if structured and self.output_schema is not None:
            entry["outputSchema"] = self.output_schema
        if self.annotations:
            entry["annotations"] = dict(self.annotations)
        return entry

    def prepare_arguments(self, arguments: Mapping[str, Any]) -> dict[str, Any]:
        values = dict(arguments)
        if self.input_schema.get("additionalProperties") is False:
            allowed = self.input_schema.get("properties") or {}
            unexpected = sorted(set(values) - set(allowed))
            if unexpected:
                raise InvalidParams(
                    f"Unsupported arguments for '{self.name}': {unexpected}. "
                    f"Supported arguments: {sorted(allowed)}."
                )
            missing = [
                key
                for key in self.input_schema.get("required", ())
                if key not in values
            ]
            if missing:
                raise InvalidParams(
                    f"Missing required arguments for '{self.name}': {missing}."
                )
        return values


class ToolRegistry:
    def __init__(self, output_schemas: Mapping[str, Any] | None = None) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._output_schemas = dict(output_schemas or {})

    def tool(
        self,
        handler: Callable[..., Any] | None = None,
        *,
        name: str | None = None,
        description: str | None = None,
        input_schema: Mapping[str, Any] | None = None,
        annotations: Mapping[str, Any] | None = None,
    ) -> Any:
        def register(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.add(
                name or fn.__name__,
                fn,
                description=description,
                input_schema=input_schema,
                annotations=annotations,
            )
            return fn

        return register if handler is None else register(handler)

    def add(
        self,
        name: str,
        handler: Callable[..., Any],
        *,
        description: str | None = None,
        input_schema: Mapping[str, Any] | None = None,
        annotations: Mapping[str, Any] | None = None,
    ) -> ToolSpec:
        if name in self._tools:
            raise ValueError(f"Duplicate MCP tool: {name}")
        spec = ToolSpec(
            name,
            handler,
            description=description,
            input_schema=input_schema,
            annotations=annotations,
            output_schema=self._output_schemas.get(name),
        )
        self._tools[name] = spec
        return spec

    def names(self) -> list[str]:
        return list(self._tools)

    def list_tools(self, *, structured: bool = False) -> list[dict[str, Any]]:
        return [spec.as_dict(structured=structured) for spec in self._tools.values()]

    def invoke(self, name: Any, arguments: Any) -> tuple[Any, bool]:
        """Run one tool and return (payload, is_error) without any transport wrapping."""
        spec = self._tools.get(name) if isinstance(name, str) else None
        if spec is None:
            raise ToolNotFound(name)
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, Mapping):
            raise InvalidParams("tools/call arguments must be an object")
        values = spec.prepare_arguments(arguments)
        try:
            payload = spec.handler(**values)
        except (TypeError, ValueError) as exc:
            return {"error": str(exc), "error_code": "invalid_arguments"}, True
        except Exception as exc:
            return {"error": str(exc), "error_code": "tool_execution_failed"}, True
        if (
            isinstance(payload, dict)
            and payload.get("ok") is False
            and "error" in payload
        ):
            return {"error_code": "tool_request_failed", **payload}, True
        return payload, False

    def call_tool(
        self, name: Any, arguments: Any, *, structured: bool = False
    ) -> dict[str, Any]:
        payload, is_error = self.invoke(name, arguments)
        return tool_result(
            payload,
            is_error=is_error,
            structured=structured and self._tools[name].output_schema is not None,
        )


_SDK_SERVER_CLS: type | None = None


class Server:
    """Zero-dependency JSON-RPC MCP tool registry and stdio server."""

    def __init__(
        self,
        name: str,
        *,
        version: str = "1.0.0",
        instructions: str | None = None,
        protocol_version: str = PROTOCOL_VERSION,
        capabilities: Mapping[str, Any] | None = None,
        output_schemas: Mapping[str, Any] | None = None,
    ) -> None:
        self.registry = ToolRegistry(output_schemas)
        self.protocol_version = protocol_version
        self._negotiated_protocol = LEGACY_PROTOCOL
        self.capabilities = dict(capabilities) if capabilities else {"tools": {}}
        self.name = name
        self.version = version
        self.instructions = instructions

    def tool(self, handler: Callable[..., Any] | None = None, **options: Any) -> Any:
        return self.registry.tool(handler, **options)

    def add_tool(
        self, name: str, handler: Callable[..., Any], **options: Any
    ) -> ToolSpec:
        return self.registry.add(name, handler, **options)

    def tool_names(self) -> list[str]:
        return self.registry.names()

    def handle_message(self, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, Mapping):
            raise InvalidParams("JSON-RPC message must be an object")
        method = message.get("method")
        request_id = message.get("id")
        if method is None or request_id is None:
            return None
        try:
            result = self.dispatch(str(method), message.get("params") or {})
        except MCPError as exc:
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": exc.code, "message": exc.message},
            }
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def dispatch(self, method: str, params: Any) -> Any:
        if method == "initialize":
            if not isinstance(params, Mapping):
                raise InvalidParams("initialize params must be an object")
            offered = params.get("protocolVersion")
            self._negotiated_protocol = (
                offered
                if offered in SUPPORTED_PROTOCOLS
                else self.protocol_version
                if offered
                else LEGACY_PROTOCOL
            )
            result: dict[str, Any] = {
                "protocolVersion": self._negotiated_protocol,
                "capabilities": self.capabilities,
                "serverInfo": {"name": self.name, "version": self.version},
            }
            if self.instructions:
                result["instructions"] = self.instructions
            return result
        if method == "ping":
            return {}
        structured = supports_structured(self._negotiated_protocol)
        if method == "tools/list":
            return {"tools": self.registry.list_tools(structured=structured)}
        if method == "tools/call":
            if not isinstance(params, Mapping):
                raise InvalidParams("tools/call params must be an object")
            return self.registry.call_tool(
                params.get("name"), params.get("arguments"), structured=structured
            )
        raise MethodNotFound(f"Method not found: {method}")

    def run_stdio(self, stdin: Any = None, stdout: Any = None) -> int:
        return serve_stdio(self, stdin, stdout)


def make_mcp_server(
    name: str,
    *,
    version: str = "1.0.0",
    instructions: str | None = None,
    protocol_version: str = PROTOCOL_VERSION,
    capabilities: Mapping[str, Any] | None = None,
    output_schemas: Mapping[str, Any] | None = None,
    use_sdk: bool = False,
) -> Server:
    """Construct a fast stdlib Server, or lazily wrap the official MCP SDK when requested."""

    if not use_sdk:
        return Server(
            name,
            version=version,
            instructions=instructions,
            protocol_version=protocol_version,
            capabilities=capabilities,
            output_schemas=output_schemas,
        )
    global _SDK_SERVER_CLS
    if _SDK_SERVER_CLS is None:
        sdk_base = sdk_server_class()
        if sdk_base is object:
            _SDK_SERVER_CLS = Server
        else:

            class _SdkBackedServer(Server, sdk_base):  # type: ignore[misc, valid-type]
                def __init__(
                    self,
                    srv_name: str,
                    *,
                    version: str = "1.0.0",
                    instructions: str | None = None,
                    protocol_version: str = PROTOCOL_VERSION,
                    capabilities: Mapping[str, Any] | None = None,
                    output_schemas: Mapping[str, Any] | None = None,
                ) -> None:
                    self.registry = ToolRegistry(output_schemas)
                    self.protocol_version = protocol_version
                    self._negotiated_protocol = LEGACY_PROTOCOL
                    self.capabilities = (
                        dict(capabilities) if capabilities else {"tools": {}}
                    )
                    sdk_base.__init__(
                        self, srv_name, version=version, instructions=instructions
                    )
                    register_sdk_handlers(self, self.registry)

            _SDK_SERVER_CLS = _SdkBackedServer
    return _SDK_SERVER_CLS(
        name,
        version=version,
        instructions=instructions,
        protocol_version=protocol_version,
        capabilities=capabilities,
        output_schemas=output_schemas,
    )
