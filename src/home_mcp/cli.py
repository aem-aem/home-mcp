"""`home-mcp`: serve the installed MCP servers over HTTP (loopback) and stop them together.

The servers are the ones `mcp_kit.discovery` finds; the port of each one is chosen by
`mcp_kit.ports`. Nothing here names a server.
"""

from __future__ import annotations

import argparse
import sys

from mcp_kit.discovery import ServerInfo, discover
from mcp_kit.launcher import Service, run_until_interrupted
from mcp_kit.ports import NoFreePortError, allocate_ports


def build_services(
    servers: list[ServerInfo], ports: dict[str, int], trace_flags: list[str]
) -> list[Service]:
    return [
        Service(
            name=server.name,
            command=(
                *server.command(),
                "--transport",
                "streamable-http",
                "--port",
                str(ports[server.name]),
                *trace_flags,
            ),
            port=ports[server.name],
        )
        for server in servers
    ]


def build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        prog="home-mcp",
        description="Démarre en HTTP (127.0.0.1) les serveurs MCP installés, avec une seule "
        "commande ; Ctrl-C les arrête tous. Les serveurs sont découverts au lancement ; le port "
        "de chacun est choisi par mcp_kit (toujours le même pour un serveur donné, tant qu'il "
        "est libre). Chaque serveur lit ses identifiants et son éventuel jeton dans le .env du "
        "dossier courant. Les lignes de chaque serveur sont préfixées de son nom.",
    )


def _add_options(p: argparse.ArgumentParser, names: list[str]) -> None:
    p.add_argument(
        "--only",
        action="append",
        metavar="SERVEUR",
        help="ne démarrer que ce serveur (répétable ; par défaut tous). Disponibles : "
        + (", ".join(names) or "aucun"),
    )
    p.add_argument(
        "--list",
        action="store_true",
        help="afficher les serveurs, leur port et leur adresse, puis quitter",
    )
    p.add_argument(
        "--trace", action="store_true", help="transmis aux serveurs : un appel par ligne"
    )
    p.add_argument(
        "--trace-bodies", action="store_true", help="transmis aux serveurs : avec les corps"
    )


def _normalise(name: str) -> str:
    return name.strip().lower().replace("-", "_")


def main(argv: list[str] | None = None) -> int:
    servers = discover()
    names = [s.name for s in servers]
    parser = build_parser()
    _add_options(parser, names)
    args = parser.parse_args(argv)
    if not servers:
        print("home-mcp: aucun serveur MCP installé (groupe mcp_kit.servers)", file=sys.stderr)
        return 2
    chosen = servers
    if args.only:
        wanted = {_normalise(n) for n in args.only}
        unknown = sorted(wanted - set(names))
        if unknown:
            print(
                f"home-mcp: serveur inconnu : {', '.join(unknown)}. "
                f"Disponibles : {', '.join(names)}",
                file=sys.stderr,
            )
            return 2
        chosen = [s for s in servers if s.name in wanted]
    try:
        ports = allocate_ports([s.name for s in chosen])
    except NoFreePortError as exc:
        print(f"home-mcp: {exc}", file=sys.stderr)
        return 2
    services = build_services(
        chosen,
        ports,
        ["--trace-bodies"] if args.trace_bodies else ["--trace"] if args.trace else [],
    )
    if args.list:
        for service in services:
            print(f"{service.name}  {service.url}")
        return 0
    command = "mcp-chat " + " ".join(f"--mcp-url {s.name}={s.url}" for s in services)
    print(f"home-mcp: pour s'y connecter : {command}", file=sys.stderr, flush=True)
    return run_until_interrupted(services)


def entry() -> None:
    raise SystemExit(main())


if __name__ == "__main__":
    entry()
