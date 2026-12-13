"""Input-schema derivation from typed handler signatures.

Kept apart from the fallback server so each module stays small and the schema
rules can be tested without a server.
"""

from __future__ import annotations

import collections.abc
import inspect
import types
import typing
from typing import Any, Callable

_JSON_TYPES = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
    dict: "object",
    list: "array",
    tuple: "array",
    type(None): "null",
}


def _annotation_schema(annotation: Any) -> dict[str, Any]:
    if annotation is inspect.Parameter.empty or annotation is Any:
        return {"type": "object"}
    origin, args = typing.get_origin(annotation), typing.get_args(annotation)
    if origin in (typing.Union, types.UnionType):
        variants = [item for item in args if item is not type(None)]
        schema = (
            _annotation_schema(variants[0])
            if len(variants) == 1
            else {"anyOf": [_annotation_schema(item) for item in variants]}
        )
        return {"anyOf": [schema, {"type": "null"}]} if type(None) in args else schema
    if origin in (list, tuple, set, frozenset):
        item = _annotation_schema(args[0]) if args else {}
        return {"type": "array", "items": item} if item else {"type": "array"}
    if isinstance(annotation, type) and issubclass(annotation, collections.abc.Mapping):
        return {"type": "object"}
    return {"type": _JSON_TYPES.get(annotation, "object")}


def schema_for(handler: Callable[..., Any]) -> dict[str, Any]:
    """Derive an MCP input schema from a handler's typed signature."""
    try:
        signature = inspect.signature(handler)
        hints = typing.get_type_hints(handler)
    except Exception:
        hints = {}
        try:
            signature = inspect.signature(handler)
        except (TypeError, ValueError):
            return {"type": "object", "properties": {}, "additionalProperties": False}
    properties: dict[str, Any] = {}
    required: list[str] = []
    for name, parameter in signature.parameters.items():
        if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
            continue
        schema = _annotation_schema(hints.get(name, parameter.annotation))
        default = parameter.default
        if default is inspect.Parameter.empty:
            required.append(name)
        elif isinstance(default, (str, int, float, bool, list, dict, type(None))):
            schema = {**schema, "default": default}
        properties[name] = schema
    result: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        result["required"] = required
    return result
