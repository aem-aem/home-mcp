"""Streamable HTTP serving: bearer-token protection around the MCP application.

The mechanics live in `mcp_kit.http_app`; this module only fixes the name of the token variable.
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from mcp_kit import http_app as kit
from mcp_kit.http_app import MCP_PATH, BearerAuthMiddleware, build_http_app, is_loopback

from .config import Settings

__all__ = [
    "MCP_PATH",
    "BearerAuthMiddleware",
    "build_http_app",
    "check_exposure",
    "is_loopback",
    "serve_http",
]

TOKEN_ENV = "SALFELD_MCP_TOKEN"


def check_exposure(settings: Settings) -> list[str]:
    """Refuse to expose the server without a token; return warnings for the remaining cases."""
    return kit.check_exposure(settings, token_env=TOKEN_ENV)


def serve_http(server: MCPServer, settings: Settings) -> None:
    kit.serve_http(server, settings, token_env=TOKEN_ENV)
