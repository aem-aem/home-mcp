"""Shared helpers for tool definitions."""

from __future__ import annotations

import logging
from typing import Any

from mcp_kit.tooling import READ_ONLY, make_safe_tool, write_annotations

__all__ = ["READ_ONLY", "JsonDict", "log", "safe_tool", "trace_log", "write_annotations"]

log = logging.getLogger("salfeld_mcp.tools")
# The per-tool call total is part of the portal trace: shown only with --trace.
trace_log = logging.getLogger("salfeld_mcp.portal.api")

safe_tool = make_safe_tool(log, trace_log)

JsonDict = dict[str, Any]
