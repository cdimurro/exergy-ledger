"""Minimal stdlib-only stand-in for the shared Exergy Lab MCP kit.

Every Exergy Lab package can be installed on its own, outside the monorepo.
When the shared kit is not importable, mcp_server falls back to this module so
the server still speaks JSON-RPC 2.0 over stdio with zero third-party
dependencies. It mirrors the kit's public contract; the shared kit is
authoritative whenever both are available.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Mapping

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

PROTOCOL_VERSION = "2024-11-05"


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


def tool_result(payload: Any, *, is_error: bool = False) -> dict[str, Any]:
    text = json.dumps(payload, indent=None if is_error else 2, default=str)
    return {"content": [{"type": "text", "text": text}], "isError": bool(is_error)}


class ToolSpec:
    __slots__ = ("name", "description", "input_schema", "handler", "annotations")

    def __init__(
        self,
        name: str,
        handler: Callable[..., Any],
        *,
        description: str | None = None,
        input_schema: Mapping[str, Any] | None = None,
        annotations: Mapping[str, Any] | None = None,
    ) -> None:
        self.name = name
        self.handler = handler
        doc = (getattr(handler, "__doc__", "") or "").strip()
        self.description = description or (doc.splitlines()[0].strip() if doc else name)
        self.input_schema = dict(input_schema) if input_schema else schema_for(handler)
        self.annotations = dict(annotations) if annotations else None

    def as_dict(self) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }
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
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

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
        )
        self._tools[name] = spec
        return spec

    def names(self) -> list[str]:
        return list(self._tools)

    def list_tools(self) -> list[dict[str, Any]]:
        return [spec.as_dict() for spec in self._tools.values()]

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
            return spec.handler(**values), False
        except MCPError as exc:
            return {"error": exc.message}, True
        except Exception as exc:
            return {"error": str(exc)}, True

    def call_tool(self, name: Any, arguments: Any) -> dict[str, Any]:
        payload, is_error = self.invoke(name, arguments)
        return tool_result(payload, is_error=is_error)


_SDK_SERVER: type = sdk_server_class()


class Server(_SDK_SERVER):  # type: ignore[misc, valid-type]
    """Tool registry plus stdio serving, and a real MCP server when the SDK exists."""

    def __init__(
        self,
        name: str,
        *,
        version: str = "1.0.0",
        instructions: str | None = None,
        protocol_version: str = PROTOCOL_VERSION,
        capabilities: Mapping[str, Any] | None = None,
    ) -> None:
        self.registry = ToolRegistry()
        self.protocol_version = protocol_version
        self.capabilities = dict(capabilities) if capabilities else {"tools": {}}
        if _SDK_SERVER is not object:
            super().__init__(name, version=version, instructions=instructions)
            register_sdk_handlers(self, self.registry)
        else:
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
            result: dict[str, Any] = {
                "protocolVersion": self.protocol_version,
                "capabilities": self.capabilities,
                "serverInfo": {"name": self.name, "version": self.version},
            }
            if self.instructions:
                result["instructions"] = self.instructions
            return result
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": self.registry.list_tools()}
        if method == "tools/call":
            if not isinstance(params, Mapping):
                raise InvalidParams("tools/call params must be an object")
            return self.registry.call_tool(params.get("name"), params.get("arguments"))
        raise MethodNotFound(f"Method not found: {method}")

    def run_stdio(self, stdin: Any = None, stdout: Any = None) -> int:
        return serve_stdio(self, stdin, stdout)
