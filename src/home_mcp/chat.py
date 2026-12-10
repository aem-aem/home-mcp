"""`home-chat`: open the agent with the installed MCP servers, started by the agent itself.

The servers are found at run time (`mcp_kit.discovery`); each one is named after its Python
package. Each runs as a child of the agent and speaks MCP on its standard input and output (stdio):
no port, no URL, no token, nothing to wait for or to stop. Leaving the conversation (`/quit`,
Ctrl-D, Ctrl-C) ends the servers with it. What the servers print goes to a log file instead of the
terminal, so it does not mix with the conversation.

At a terminal, `home-chat` first asks which servers to start (each one costs time and memory).
`--servers` answers in advance; without a terminal, every server is started.

To serve the same servers over HTTP (another machine, several clients), use `home-mcp`.
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import shlex
import sys
from collections.abc import Callable
from pathlib import Path

from mcp_kit.discovery import ServerInfo, discover

from .prompt import write_prompt

DEFAULT_LOG = "~/.local/state/home-mcp/servers.log"
LOG_TAIL = 15
ALL_WORDS = {"*", "all", "tous", "tout"}


class SelectionError(ValueError):
    """The choice of servers cannot be understood. The message says what to type instead."""


def _has_option(args: list[str], option: str) -> bool:
    return any(a == option or a.startswith(f"{option}=") for a in args)


# --- which servers ---------------------------------------------------------------------------


def parse_selection(text: str, servers: list[ServerInfo]) -> list[ServerInfo]:
    """`1 3`, `1,3`, `*`, `my_pkg`, `my-pkg`... to servers, in menu order."""
    tokens = [t for t in re.split(r"[,\s]+", text.strip().lower()) if t]
    if not tokens:
        raise SelectionError(
            f"Rien de choisi : tapez un numéro de 1 à {len(servers)}, ou * pour tous"
        )
    chosen: set[str] = set()
    for token in tokens:
        if token in ALL_WORDS:
            return list(servers)
        if token.isdigit():
            number = int(token)
            if not 1 <= number <= len(servers):
                raise SelectionError(
                    f"Numéro inconnu : {number}. "
                    f"Tapez un numéro de 1 à {len(servers)}, ou * pour tous"
                )
            chosen.add(servers[number - 1].name)
            continue
        wanted = token.replace("-", "_")
        if wanted not in {s.name for s in servers}:
            raise SelectionError(
                f"Serveur inconnu : {token!r}. Disponibles : {', '.join(s.name for s in servers)}"
            )
        chosen.add(wanted)
    return [s for s in servers if s.name in chosen]


def ask_servers(
    servers: list[ServerInfo],
    read: Callable[[str], str] | None = None,
    write: Callable[[str], None] | None = None,
) -> list[ServerInfo]:
    """Show the servers (package names, numbered from 1) and read the choice."""
    ask = read or input  # looked up now, so that a test (or a wrapper) can replace `input`
    say = write or (lambda text: print(text, file=sys.stderr, flush=True))
    width = max(len(s.name) for s in servers)
    say("Serveurs MCP disponibles :")
    for number, server in enumerate(servers, 1):
        say(f"  {number}. {server.name.ljust(width)}  {server.title()}")
    while True:
        answer = ask("Numéro du serveur à lancer (plusieurs : 1 3), * pour tous : ")
        try:
            return parse_selection(answer, servers)
        except SelectionError as exc:
            say(str(exc))


# --- the agent -------------------------------------------------------------------------------


def server_commands(servers: list[ServerInfo]) -> list[str]:
    """One `--mcp-command` value per server: `NAME=command`, the name being the package's."""
    return [f"{server.name}={shlex.join(server.command())}" for server in servers]


def build_chat_argv(
    extra: list[str], *, log_target: str, servers: list[ServerInfo] | None = None
) -> list[str]:
    """The arguments of `mcp-chat`: the servers, the prompt, the approval. `extra` wins."""
    chosen = servers if servers is not None else discover()
    argv: list[str] = []
    if not _has_option(extra, "--mcp-url") and not _has_option(extra, "--mcp-command"):
        for command in server_commands(chosen):
            argv += ["--mcp-command", command]
    if not _has_option(extra, "--mcp-log"):
        argv += ["--mcp-log", log_target]
    if not _has_option(extra, "--system-prompt-file") and chosen:
        argv += ["--system-prompt-file", write_prompt(chosen)]
    if not _has_option(extra, "--approval"):
        argv += ["--approval", "confirm-flag"]
    return [*argv, *extra]


def build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        prog="home-chat",
        description="Ouvre la conversation avec l'agent et les serveurs MCP installés (découverts "
        "au lancement, chacun nommé d'après son paquet Python), que l'agent lance lui-même en "
        "stdio : ils s'arrêtent avec lui (/quit, Ctrl-D, Ctrl-C). Dans un terminal, demande "
        "d'abord lesquels lancer. Les autres options sont transmises à mcp-chat : "
        'home-chat --trace, home-chat --read-only, home-chat "Une question ?"…',
    )


def _add_options(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--servers",
        metavar="CHOIX",
        help='les serveurs à lancer, sans poser la question : numéros du menu ("1,3"), noms de '
        'paquet ("mon_paquet_mcp") ou "*" pour tous',
    )
    p.add_argument(
        "--show-server-logs",
        action="store_true",
        help="afficher aussi les messages des serveurs dans le terminal (sinon : fichier seul)",
    )
    p.add_argument(
        "--server-log", default=DEFAULT_LOG, help=f"fichier des messages (défaut {DEFAULT_LOG})"
    )


def _tail(path: Path, count: int) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-count:]
    except OSError:
        return []


def _choose(
    args: argparse.Namespace, extra: list[str], servers: list[ServerInfo]
) -> list[ServerInfo] | None:
    """The servers to start; None when there is nothing to choose (the user brings their own)."""
    if _has_option(extra, "--mcp-url") or _has_option(extra, "--mcp-command"):
        return None
    if not servers:
        raise SelectionError("Aucun serveur MCP installé (groupe mcp_kit.servers)")
    if args.servers is not None:
        return parse_selection(args.servers, servers)
    if sys.stdin.isatty():
        try:
            return ask_servers(servers)
        except EOFError:
            raise SelectionError("Aucun serveur choisi") from None
    return servers  # no terminal to ask on: every server


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    _add_options(parser)
    args, extra = parser.parse_known_args(argv)
    if importlib.util.find_spec("strands") is None:
        print("home-chat: l'agent n'est pas installé. Lancez : uv sync", file=sys.stderr)
        return 2
    try:
        selected = _choose(args, extra, discover())
    except SelectionError as exc:
        print(f"home-chat: {exc}", file=sys.stderr)
        return 2

    log_path = Path(args.server_log).expanduser()
    log_target = "-" if args.show_server_logs else str(log_path)

    from mcp_chat import cli

    code = cli.main(build_chat_argv(extra, log_target=log_target, servers=selected))
    if code == 2 and not args.show_server_logs and log_path.is_file():
        # Exit code 2 is a start-up problem (a server that would not start, a missing setting).
        lines = _tail(log_path, LOG_TAIL)
        if lines:
            print(f"home-chat: dernières lignes des serveurs ({log_path}) :", file=sys.stderr)
            print("\n".join(lines), file=sys.stderr)
    return code


def entry() -> None:
    raise SystemExit(main())


if __name__ == "__main__":
    entry()
