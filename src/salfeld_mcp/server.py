"""Server construction and entry point (stdio)."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace

from mcp.server.mcpserver import MCPServer

from mcp_kit.cli import add_serve_arguments, serve_overrides

from . import __version__
from .config import Settings, load_settings
from .context import AppContext
from .errors import ConfigError
from .http_app import check_exposure, serve_http
from .logging_setup import setup_logging
from .tools import read_tools, write_tools

log = logging.getLogger("salfeld_mcp.server")

INSTRUCTIONS = (
    "Unofficial access to a parent's Salfeld Child Control account. "
    "Durations are returned as {seconds, text}. Times are in the configured timezone."
)


def build_server(settings: Settings, app: AppContext | None = None) -> MCPServer:
    context = app or AppContext.create(settings)

    @asynccontextmanager
    async def lifespan(_server: MCPServer) -> AsyncIterator[AppContext]:
        try:
            yield context
        finally:
            await context.client.aclose()

    server = MCPServer("salfeld", instructions=INSTRUCTIONS, version=__version__, lifespan=lifespan)
    read_tools.register(server, context)
    if not settings.read_only:
        write_tools.register(server, context)
    return server


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="salfeld-mcp",
        description="Serveur MCP non officiel pour Salfeld Child Control.",
    )
    add_serve_arguments(parser, prefix="SALFELD", portal="portail Salfeld")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    try:
        settings = load_settings()
        overrides = serve_overrides(args)
        settings = replace(settings, **overrides)
        if settings.transport == "streamable-http":
            check_exposure(settings)
    except ConfigError as exc:
        print(f"salfeld-mcp: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    setup_logging(settings.log_level, secrets=settings.secrets, trace_api=settings.trace_api)
    log.info(
        "starting salfeld-mcp %s (transport=%s, read_only=%s)",
        __version__,
        settings.transport,
        settings.read_only,
    )
    server = build_server(settings)
    if settings.transport == "streamable-http":
        serve_http(server, settings)
    else:
        server.run("stdio")


if __name__ == "__main__":
    main()
