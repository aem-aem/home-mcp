"""Base errors. Messages are safe to show to the assistant: no secrets, no headers."""

from __future__ import annotations


class ServerError(Exception):
    """Base class of every error a server shows to its MCP client: `str(error)` is the message."""


class ConfigError(ServerError):
    """Invalid or missing configuration. Names the variable, never its value."""
