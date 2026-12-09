"""`home-chat`: start both MCP servers in the background and open the agent in front of them.

Leaving the conversation (`/quit`, Ctrl-D, Ctrl-C) stops the servers. The servers' own messages go
to a log file instead of the terminal, so they do not mix with the conversation.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import sys
from pathlib import Path

from mcp_kit.launcher import Service, run_foreground_blocking

from .cli import SERVERS, _executable, build_services

# One `--mcp-url` per server; the token variable is read only if it is set (loopback needs none).
TOKEN_ENV = {"salfeld": "SALFELD_MCP_TOKEN", "ariston": "ARISTON_MCP_TOKEN"}
DEFAULT_LOG = "~/.local/state/home-mcp/servers.log"
LOG_TAIL = 15


def default_prompt() -> str:
    """The combined prompt of this repository, wherever the command is started from."""
    in_repo = Path(__file__).resolve().parents[2] / "prompts" / "maison.fr.md"
    return str(in_repo if in_repo.is_file() else Path("prompts/maison.fr.md"))


def _has_option(args: list[str], option: str) -> bool:
    return any(a == option or a.startswith(f"{option}=") for a in args)


def build_chat_command(ports: dict[str, int], extra: list[str]) -> list[str]:
    """`mcp-chat` with the right servers, prompt and approval. Anything in `extra` wins."""
    command = [_executable("mcp-chat")]
    if not _has_option(extra, "--mcp-url"):
        for key in SERVERS:
            command += ["--mcp-url", f"http://127.0.0.1:{ports[key]}/mcp,{TOKEN_ENV[key]}"]
    if not _has_option(extra, "--system-prompt-file"):
        command += ["--system-prompt-file", default_prompt()]
    if not _has_option(extra, "--approval"):
        command += ["--approval", "confirm-flag"]
    return [*command, *extra]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="home-chat",
        description="Démarre les serveurs MCP Salfeld et Ariston en arrière-plan, ouvre la "
        "conversation avec l'agent, et arrête les serveurs quand vous quittez (/quit, Ctrl-D, "
        "Ctrl-C). Les autres options sont transmises à mcp-chat : home-chat --trace, "
        'home-chat --read-only, home-chat "Comment va le chauffe-eau ?"…',
    )
    p.add_argument("--salfeld-port", type=int, default=SERVERS["salfeld"][1])
    p.add_argument("--ariston-port", type=int, default=SERVERS["ariston"][1])
    p.add_argument(
        "--show-server-logs",
        action="store_true",
        help="afficher aussi les messages des serveurs dans le terminal (sinon : fichier seul)",
    )
    p.add_argument(
        "--server-log", default=DEFAULT_LOG, help=f"fichier des messages (défaut {DEFAULT_LOG})"
    )
    return p


def _open_log(path: str):
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    return target, os.fdopen(fd, "w", encoding="utf-8", buffering=1)


def _tail(path: Path, count: int) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-count:]
    except OSError:
        return []


def main(argv: list[str] | None = None) -> int:
    args, extra = build_parser().parse_known_args(argv)
    ports = {"salfeld": args.salfeld_port, "ariston": args.ariston_port}
    for key, port in ports.items():
        if not 1 <= port <= 65535:
            print(
                f"home-chat: le port de {key} doit être compris entre 1 et 65535", file=sys.stderr
            )
            return 2
    if ports["salfeld"] == ports["ariston"]:
        print("home-chat: les deux serveurs ne peuvent pas partager un port", file=sys.stderr)
        return 2
    if importlib.util.find_spec("strands") is None:
        print(
            "home-chat: l'agent n'est pas installé. Lancez : uv sync --extra agent",
            file=sys.stderr,
        )
        return 2

    log_path, log = _open_log(args.server_log)

    failed = False

    def write(line: str) -> None:
        nonlocal failed
        log.write(line + "\n")
        if line.endswith(("n'a pas démarré.", "fermeture de la conversation.")):
            failed = True  # a message of the launcher itself: always shown
            print(f"home-chat: {line}", file=sys.stderr, flush=True)
        elif args.show_server_logs:
            print(line, file=sys.stderr, flush=True)

    services: list[Service] = build_services(list(SERVERS), ports, [])
    try:
        code = run_foreground_blocking(services, build_chat_command(ports, extra), write=write)
    finally:
        log.close()
    if failed and not args.show_server_logs:
        lines = _tail(log_path, LOG_TAIL)
        if lines:
            print(f"home-chat: dernières lignes des serveurs ({log_path}) :", file=sys.stderr)
            print("\n".join(lines), file=sys.stderr)
    return code


def entry() -> None:
    raise SystemExit(main())


if __name__ == "__main__":
    entry()
