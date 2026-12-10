"""Server construction and entry point (stdio or Streamable HTTP)."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace

from mcp.server.mcpserver import MCPServer

from mcp_kit import http_app
from mcp_kit.cli import add_serve_arguments, serve_overrides
from mcp_kit.errors import ConfigError
from mcp_kit.logging_setup import setup_logging

from . import __version__
from .client import API_LOGGER
from .config import Settings, load_settings
from .context import AppContext
from .tools import register_read_tools, register_write_tools

log = logging.getLogger("tapo_mcp.server")

TOKEN_ENV = "TAPO_MCP_TOKEN"
INSTRUCTIONS = (
    "Unofficial access to a TP-Link Tapo smart plug through the TP-Link cloud. get_status says "
    "whether it is on and online, get_timer shows the timer in progress. set_status and "
    "set_timer change the plug: preview first, then confirm=true only after the user agrees."
)


def build_server(settings: Settings, app: AppContext | None = None) -> MCPServer:
    context = app or AppContext.create(settings)

    @asynccontextmanager
    async def lifespan(_server: MCPServer) -> AsyncIterator[AppContext]:
        try:
            yield context
        finally:
            await context.client.aclose()

    server = MCPServer("tapo", instructions=INSTRUCTIONS, version=__version__, lifespan=lifespan)
    register_read_tools(server, context)
    if not settings.read_only:
        register_write_tools(server, context)
    return server


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="tapo-mcp",
        description="Serveur MCP non officiel pour une prise TP-Link Tapo P100 (nuage TP-Link).",
    )
    add_serve_arguments(parser, prefix="TAPO", portal="nuage TP-Link")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    try:
        settings = load_settings()
        settings = replace(settings, **serve_overrides(args))
        if settings.transport == "streamable-http":
            http_app.check_exposure(settings, token_env=TOKEN_ENV)
    except ConfigError as exc:
        print(f"tapo-mcp: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    setup_logging("tapo_mcp", API_LOGGER, settings.log_level, settings.secrets, settings.trace_api)
    log.info(
        "starting tapo-mcp %s (transport=%s, read_only=%s)",
        __version__,
        settings.transport,
        settings.read_only,
    )
    server = build_server(settings)
    if settings.transport == "streamable-http":
        http_app.serve_http(server, settings, token_env=TOKEN_ENV)
    else:
        server.run("stdio")


if __name__ == "__main__":
    main()
