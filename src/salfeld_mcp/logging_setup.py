"""Logging to stderr only (stdout carries the MCP protocol) with secret masking.

The mechanics live in `mcp_kit.logging_setup`; this module fixes the Salfeld logger names.
"""

from __future__ import annotations

from collections.abc import Iterable

from mcp_kit.logging_setup import MASK, SecretFilter, redact, register_secrets

__all__ = ["API_LOGGER", "MASK", "SecretFilter", "redact", "register_secrets", "setup_logging"]

API_LOGGER = "salfeld_mcp.portal.api"


def setup_logging(level: str = "INFO", secrets: Iterable[str] = (), trace_api: str = "off") -> None:
    """Configure the `salfeld_mcp` logger. Idempotent. Portal-call lines only with tracing."""
    from mcp_kit.logging_setup import setup_logging as configure

    configure("salfeld_mcp", API_LOGGER, level, secrets, trace_api)
