"""`home-mcp`: start salfeld-mcp and ariston-mcp (HTTP, loopback) and stop them together."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mcp_kit.launcher import Service, run_until_interrupted

SERVERS = {"salfeld": ("salfeld-mcp", 8000), "ariston": ("ariston-mcp", 8001)}


def _executable(name: str) -> str:
    """The console script of this environment (next to the running Python), else the bare name."""
    candidate = Path(sys.executable).parent / name
    return str(candidate) if candidate.exists() else name


def build_services(only: list[str], ports: dict[str, int], trace_flags: list[str]) -> list[Service]:
    services = []
    for key in only:
        command, _ = SERVERS[key]
        services.append(
            Service(
                name=key,
                command=(
                    _executable(command),
                    "--transport",
                    "streamable-http",
                    "--port",
                    str(ports[key]),
                    *trace_flags,
                ),
                port=ports[key],
            )
        )
    return services


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="home-mcp",
        description="Démarre les serveurs MCP Salfeld et Ariston en HTTP (127.0.0.1) avec une "
        "seule commande ; Ctrl-C les arrête tous. Chaque serveur lit ses identifiants et son "
        "éventuel jeton dans le .env du dossier courant. Les lignes de chaque serveur sont "
        "préfixées de son nom.",
    )
    p.add_argument(
        "--only",
        action="append",
        choices=sorted(SERVERS),
        help="ne démarrer que ce serveur (répétable ; par défaut les deux)",
    )
    p.add_argument("--salfeld-port", type=int, default=SERVERS["salfeld"][1])
    p.add_argument("--ariston-port", type=int, default=SERVERS["ariston"][1])
    p.add_argument(
        "--trace", action="store_true", help="transmis aux serveurs : un appel par ligne"
    )
    p.add_argument(
        "--trace-bodies", action="store_true", help="transmis aux serveurs : avec les corps"
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    ports = {"salfeld": args.salfeld_port, "ariston": args.ariston_port}
    for key, port in ports.items():
        if not 1 <= port <= 65535:
            print(f"home-mcp: le port de {key} doit être compris entre 1 et 65535", file=sys.stderr)
            return 2
    if args.only is None and ports["salfeld"] == ports["ariston"]:
        print("home-mcp: les deux serveurs ne peuvent pas partager un port", file=sys.stderr)
        return 2
    flags = ["--trace-bodies"] if args.trace_bodies else ["--trace"] if args.trace else []
    services = build_services(args.only or list(SERVERS), ports, flags)
    return run_until_interrupted(services)


def entry() -> None:
    raise SystemExit(main())


if __name__ == "__main__":
    entry()
