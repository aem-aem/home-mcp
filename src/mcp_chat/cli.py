"""Command line for mcp-chat: a conversation, or a single question."""

from __future__ import annotations

import argparse
import asyncio
import json
import signal
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TextIO

from . import __version__
from .answers import is_yes
from .config import (
    APPROVAL_POLICIES,
    DEFAULT_APPROVAL,
    DEFAULT_TOKEN_ENV,
    ChatConfigError,
    ChatSettings,
    load_settings,
)
from .core import ChatAgent, PendingApproval
from .errors import ChatError
from .logs import configure_logging
from .prompt import PromptError
from .trace import DEFAULT_TRACE_CHARS, TraceEvent, format_event

HELP = """Commandes :
  /prompt             afficher le prompt système actuel
  /prompt <fichier>   charger un autre prompt (la conversation repart de zéro)
  /tools              lister les outils du serveur
  /reset              effacer la conversation
  /help               cette aide
  /quit               quitter (ou Ctrl-D)"""


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mcp-chat",
        description="Agent en ligne de commande pour un serveur MCP (Streamable HTTP) et un LLM "
        "compatible OpenAI. Sans question en argument, ouvre une conversation.",
        epilog="La clé d'API se donne uniquement par la variable LLM_API_KEY (environnement ou "
        ".env), jamais en option. Le jeton du serveur MCP se lit dans la variable dont "
        "--mcp-token-env donne le nom.",
    )
    p.add_argument("question", nargs="?", help="une question à poser, puis quitter")
    p.add_argument(
        "--mcp-url",
        action="append",
        help="URL d'un serveur MCP, ex. http://HOTE:PORT/mcp (MCP_URL). Répétez l'option "
        'pour plusieurs serveurs ; "URL,VARIABLE" donne à ce serveur son propre jeton, lu dans '
        'VARIABLE (sinon --mcp-token-env) ; "NOM=URL" nomme le serveur : si deux serveurs ont un '
        'outil de même nom, ces outils deviennent "NOM_outil". Dans MCP_URL, séparez les serveurs '
        "par des espaces",
    )
    p.add_argument(
        "--mcp-command",
        action="append",
        metavar="COMMANDE",
        help="commande d'un serveur MCP que l'agent lance lui-même et auquel il parle sur son "
        'entrée et sa sortie standard (stdio), ex. "mon-serveur-mcp --option" ; répétable. '
        "\"NOM=COMMANDE\" nomme le serveur (comme NOM=URL). Il s'arrête avec l'agent. Le "
        "serveur reçoit l'environnement de l'agent",
    )
    p.add_argument(
        "--mcp-log",
        metavar="FICHIER",
        help="fichier qui reçoit ce que les serveurs lancés par --mcp-command écrivent "
        '(défaut ou "-" : ce terminal, sur stderr)',
    )
    p.add_argument(
        "--mcp-token-env",
        metavar="NOM",
        help="nom de la variable qui contient le jeton des serveurs MCP, sauf de ceux qui "
        f"donnent la leur (défaut {DEFAULT_TOKEN_ENV})",
    )
    p.add_argument("--base-url", help="URL de base de l'API compatible OpenAI (LLM_BASE_URL)")
    p.add_argument("--model", help="nom du modèle (LLM_MODEL)")
    p.add_argument(
        "--system-prompt-file",
        metavar="FICHIER",
        help="prompt système (AGENT_PROMPT_FILE). Marques remplies : {{date}} {{time}} "
        "{{weekday}} {{timezone}}",
    )
    p.add_argument(
        "--approval",
        choices=APPROVAL_POLICIES,
        help="writes : tout outil non déclaré en lecture seule demande l'accord ; "
        "confirm-flag : seulement les appels avec confirm=true ; none : jamais "
        f"(AGENT_APPROVAL, défaut {DEFAULT_APPROVAL})",
    )
    p.add_argument("--temperature", help="température du LLM, 0 à 2 (LLM_TEMPERATURE)")
    p.add_argument("--max-tokens", help="longueur maximale d'une réponse (LLM_MAX_TOKENS)")
    p.add_argument(
        "--read-only",
        action="store_true",
        default=None,
        help="n'exposer que les outils en lecture seule",
    )
    p.add_argument("--timezone", help="fuseau horaire des marques de date (AGENT_TIMEZONE)")
    p.add_argument(
        "--trace",
        action="store_true",
        help="afficher sur stderr chaque appel d'outil, son résultat et les approbations",
    )
    p.add_argument(
        "--trace-chars",
        type=int,
        default=DEFAULT_TRACE_CHARS,
        metavar="N",
        help=f"longueur maximale des arguments et résultats affichés par --trace "
        f"(défaut {DEFAULT_TRACE_CHARS}, 0 = tout afficher)",
    )
    p.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="afficher aussi les avis habituellement masqués de Strands (journaux sur stderr)",
    )
    p.add_argument("--env-file", default=None, help="fichier .env à lire (défaut ./.env)")
    p.add_argument("--version", action="version", version=f"mcp-chat {__version__}")
    return p


@dataclass
class Console:
    """Everything the CLI reads and writes, so tests can replace it."""

    read: Callable[[str], str]
    out: TextIO
    err: TextIO
    # Called after an approval answer is read: keeps "o" / "n" out of the Up-arrow history.
    forget_last_answer: Callable[[], None] = lambda: None

    def say(self, text: str = "") -> None:
        print(text, file=self.out, flush=True)

    def note(self, text: str) -> None:
        print(text, file=self.err, flush=True)

    def confirm(self, approval: PendingApproval) -> bool:
        arguments = json.dumps(approval.arguments, ensure_ascii=False, indent=2)
        self.note(f"\n⚠  Action demandée : {approval.tool}\n{arguments}")
        try:
            answer = self.read("Autoriser ? [o/N] ")
            self.forget_last_answer()
            return is_yes(answer)
        except EOFError:
            self.note("(pas de réponse : refusé)")
            return False


async def exchange(agent: ChatAgent, text: str, console: Console) -> None:
    """One question, including every approval it triggers."""
    turn = await agent.ask(text)
    while turn.needs_approval:
        decisions = {a.id: console.confirm(a) for a in turn.approvals}
        turn = await agent.resolve(decisions)
    console.say(turn.text or "(réponse vide)")


async def handle_command(line: str, agent: ChatAgent, console: Console) -> bool:
    """Run a /command. Returns False when the session should end."""
    command, _, argument = line.partition(" ")
    argument = argument.strip()
    if command in ("/quit", "/exit"):
        return False
    if command == "/help":
        console.say(HELP)
    elif command == "/tools":
        console.say("\n".join(agent.tool_names) or "(aucun outil)")
    elif command == "/reset":
        agent.reset()
        console.note("Conversation effacée.")
    elif command == "/prompt":
        if not argument:
            console.say(agent.system_prompt)
        else:
            try:
                agent.set_prompt(argument)
            except PromptError as exc:
                console.note(str(exc))
            else:
                console.note(f"Prompt chargé depuis {argument}. Conversation repartie de zéro.")
    else:
        console.note(f"Commande inconnue : {command}. Tapez /help.")
    return True


async def run(
    settings: ChatSettings,
    question: str | None,
    console: Console,
    agent_factory: Callable[[ChatSettings], ChatAgent],
    *,
    trace: bool = False,
    trace_chars: int = DEFAULT_TRACE_CHARS,
) -> int:
    if settings.approval == "none":
        console.note(
            "⚠  Approbation désactivée (--approval none) : aucun appel ne demandera d'accord."
        )
    agent = agent_factory(settings)
    if trace:

        def show(event: TraceEvent) -> None:
            console.note(format_event(event, limit=trace_chars, secrets=settings.secrets))

        agent.on_event = show
    try:
        await agent.start()
    except ChatError as exc:
        console.note(str(exc))
        return 2
    try:
        urls = ", ".join(m.label for m in settings.servers)
        console.note(f"Connecté à {urls} : {len(agent.tool_names)} outils.")
        if question:
            try:
                await exchange(agent, question, console)
            except ChatError as exc:
                console.note(str(exc))
                return 1
            return 0
        console.note("Tapez /help pour les commandes, /quit pour quitter.")
        while True:
            try:
                line = console.read("> ").strip()
            except EOFError:
                console.note("")
                return 0
            if not line:
                continue
            if line.startswith("/"):
                if not await handle_command(line, agent, console):
                    return 0
                continue
            try:
                await exchange(agent, line, console)
            except ChatError as exc:
                console.note(str(exc))
    finally:
        await agent.close()


def enable_line_editing() -> Callable[[], None] | None:
    """Arrow keys at the prompt: Up recalls the previous messages, Left/Right edit the line.

    `input()` does this by itself once the `readline` module is loaded. Returns a function that
    removes the last history entry (used for approval answers), or None when readline is not
    available on this Python (then the prompt simply has no history).
    """
    try:
        import readline
    except ImportError:
        return None

    def forget_last() -> None:
        length = readline.get_current_history_length()
        if length:
            readline.remove_history_item(length - 1)

    return forget_last


def _raise_interrupt(signum: int, frame: Any) -> None:
    raise KeyboardInterrupt


def main(
    argv: list[str] | None = None,
    *,
    console: Console | None = None,
    agent_factory: Callable[[ChatSettings], ChatAgent] | None = None,
) -> int:
    if console is None:
        forget = enable_line_editing()
        console = Console(read=input, out=sys.stdout, err=sys.stderr)
        if forget is not None:
            console.forget_last_answer = forget
    args = vars(build_parser().parse_args(argv))
    question = args.pop("question")
    env_file = args.pop("env_file")
    configure_logging(bool(args.pop("verbose")))
    trace = bool(args.pop("trace"))
    trace_chars = int(args.pop("trace_chars"))
    if trace_chars < 0:
        console.note("mcp-chat : --trace-chars doit être positif ou nul")
        return 2
    try:
        settings = load_settings(args, env_file=env_file)
    except ChatConfigError as exc:
        console.note(f"mcp-chat : {exc}")
        return 2
    factory: Callable[[ChatSettings], Any] = agent_factory or ChatAgent
    # With asyncio's own Ctrl-C handler, a first Ctrl-C typed at the prompt does nothing until
    # Enter is pressed (input() blocks the event loop). This handler interrupts at once.
    in_main_thread = threading.current_thread() is threading.main_thread()
    previous = signal.signal(signal.SIGINT, _raise_interrupt) if in_main_thread else None
    try:
        return asyncio.run(
            run(settings, question, console, factory, trace=trace, trace_chars=trace_chars)
        )
    except KeyboardInterrupt:
        console.note("\nInterrompu.")
        return 130
    finally:
        if previous is not None:
            signal.signal(signal.SIGINT, previous)


if __name__ == "__main__":
    raise SystemExit(main())
