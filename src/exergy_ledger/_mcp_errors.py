"""JSON-RPC error types shared by the MCP fallback server and its transport.

Kept in a leaf module with no internal imports so the server and transport can
both depend on it without importing each other.
"""

from __future__ import annotations

from typing import Any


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
