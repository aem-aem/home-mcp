"""Command-line options shared by the servers: transport, listening address, call trace."""

from __future__ import annotations

import argparse
from typing import Any

from .config import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_TRACE_API_CHARS,
    TRANSPORTS,
)
from .errors import ConfigError


def add_serve_arguments(parser: argparse.ArgumentParser, *, prefix: str, portal: str) -> None:
    """Add --transport, --host, --port, --trace, --trace-bodies, --trace-chars."""
    parser.add_argument(
        "--transport",
        choices=TRANSPORTS,
        help=f"stdio (défaut) ou streamable-http (variable {prefix}_MCP_TRANSPORT)",
    )
    parser.add_argument("--host", help=f"hôte d'écoute en HTTP (défaut {DEFAULT_HOST})")
    parser.add_argument("--port", type=int, help=f"port d'écoute en HTTP (défaut {DEFAULT_PORT})")
    parser.add_argument(
        "--trace",
        action="store_true",
        help=f"afficher sur stderr une ligne par appel fait au {portal}, et le total "
        f"de chaque outil (rien n'est affiché sans cette option ; variable {prefix}_TRACE_API)",
    )
    parser.add_argument(
        "--trace-bodies",
        action="store_true",
        help="comme --trace, avec en plus le corps envoyé et le début de la réponse "
        "(peut contenir des données personnelles)",
    )
    parser.add_argument(
        "--trace-chars",
        type=int,
        metavar="N",
        help="longueur des corps affichés par --trace-bodies (défaut "
        f"{DEFAULT_TRACE_API_CHARS}, 0 = tout)",
    )


def serve_overrides(args: argparse.Namespace) -> dict[str, Any]:
    """Settings fields set on the command line (they win over the environment)."""
    overrides: dict[str, Any] = {}
    if args.transport:
        overrides["transport"] = args.transport
    if args.host:
        overrides["host"] = args.host
    if args.trace_bodies:
        overrides["trace_api"] = "bodies"
    elif args.trace:
        overrides["trace_api"] = "calls"
    if args.trace_chars is not None:
        if args.trace_chars < 0:
            raise ConfigError("--trace-chars doit être positif ou nul")
        overrides["trace_api_chars"] = args.trace_chars
    if args.port is not None:
        if not 1 <= args.port <= 65535:
            raise ConfigError("--port doit être compris entre 1 et 65535")
        overrides["port"] = args.port
    return overrides
