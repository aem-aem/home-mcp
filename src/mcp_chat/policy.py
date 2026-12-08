"""Which tool calls need a human yes. Pure functions, no Strands import.

The policy looks at the MCP annotations of the tool (readOnlyHint) and, for `confirm-flag`, at a
boolean `confirm` argument. It never relies on tool names.
"""

from __future__ import annotations

from typing import Any

from .config import APPROVAL_POLICIES

_TRUE = {"true", "1", "yes", "y", "on", "oui"}


def is_read_only(tool: Any) -> bool:
    """True only if the MCP annotations say readOnlyHint=true. Unknown means not read-only."""
    annotations = getattr(getattr(tool, "mcp_tool", None), "annotations", None)
    if annotations is None:
        spec = getattr(tool, "tool_spec", None) or {}
        raw = spec.get("annotations") if isinstance(spec, dict) else None
        return bool(isinstance(raw, dict) and raw.get("readOnlyHint") is True)
    for attribute in ("read_only_hint", "readOnlyHint"):
        value = getattr(annotations, attribute, None)
        if value is not None:
            return value is True
    return False


def _schema_properties(tool: Any) -> dict[str, Any]:
    spec = getattr(tool, "tool_spec", None) or {}
    schema = (spec.get("inputSchema") or {}).get("json") or {}
    props = schema.get("properties")
    return props if isinstance(props, dict) else {}


def _truthy(value: Any) -> bool:
    """A model may send "true" or 1 for a boolean; the server would coerce it, so we must too."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int | float):
        return value == 1
    if isinstance(value, str):
        return value.strip().lower() in _TRUE
    return False


def needs_approval(policy: str, tool: Any, arguments: dict[str, Any]) -> bool:
    if policy not in APPROVAL_POLICIES:
        raise ValueError(f"unknown approval policy: {policy}")
    if policy == "none" or is_read_only(tool):
        return False
    if policy == "writes":
        return True
    # confirm-flag: a tool that previews first is only gated when the call actually applies.
    # A write tool that has no `confirm` argument can not preview, so it is always gated.
    if "confirm" in _schema_properties(tool):
        return _truthy(arguments.get("confirm"))
    return True
