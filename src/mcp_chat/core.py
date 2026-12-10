"""The agent core. No print, no input, no command line: a CLI or a web page can sit on top."""

from __future__ import annotations

import asyncio
import importlib.util
import logging
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

from .config import ChatSettings, McpServer
from .errors import ChatError
from .policy import is_read_only
from .prompt import read_prompt, render_prompt
from .trace import APPROVAL_ANSWERED, APPROVAL_ASKED, TraceEvent

log = logging.getLogger("mcp_chat")


@dataclass(frozen=True)
class PendingApproval:
    """A tool call that waits for a human yes or no."""

    id: str
    tool: str
    arguments: dict[str, Any]


@dataclass
class Turn:
    """The outcome of one step: the model's text, or approvals to answer first."""

    text: str = ""
    approvals: list[PendingApproval] = field(default_factory=list)

    @property
    def needs_approval(self) -> bool:
        return bool(self.approvals)


INSTALL_HINT = "Lancez : uv sync"


def require_agent_deps() -> None:
    """Say how to get Strands and the OpenAI client if they are missing, instead of crashing.

    Only looks for them: importing the OpenAI client takes about 0.3 s, which is better spent
    while the servers are starting (see `ChatAgent.start`).
    """
    if any(importlib.util.find_spec(name) is None for name in ("strands", "openai")):
        raise ChatError(f"Le SDK Strands n'est pas installé. {INSTALL_HINT}")


def build_model(settings: ChatSettings) -> Any:
    from strands.models.openai import OpenAIModel

    return OpenAIModel(
        client_args={"api_key": settings.llm_api_key, "base_url": settings.llm_base_url},
        model_id=settings.llm_model,
        params={"temperature": settings.temperature, "max_tokens": settings.max_tokens},
    )


def build_mcp_client(server: McpServer, errlog: TextIO | None = None) -> Any:
    """A Strands client for an HTTP server, or for a server started here and spoken to on stdio."""
    from strands.tools.mcp import MCPClient

    if server.command:
        from mcp.client.stdio import StdioServerParameters, stdio_client

        params = StdioServerParameters(
            command=server.command[0],
            args=list(server.command[1:]),
            # The whole environment: the servers read their own settings (and a proxy) from it.
            env=dict(os.environ),
        )
        log_to = errlog if errlog is not None else sys.stderr
        return MCPClient(lambda: stdio_client(params, errlog=log_to), startup_timeout=15)
    headers = {"Authorization": f"Bearer {server.token}"} if server.token else None
    return MCPClient(url=server.url, headers=headers, startup_timeout=15)


def _open_server_log(target: str | None) -> TextIO | None:
    """The file that receives what the stdio servers print (private, rewritten each time)."""
    if not target or target == "-":
        return None
    path = Path(target).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    return os.fdopen(fd, "w", encoding="utf-8", buffering=1)


def _name_tools(
    servers: tuple[McpServer, ...], listed: list[Any]
) -> tuple[list[Any], dict[str, dict[str, str]]]:
    """All the tools, with the name each one has in this session.

    A tool keeps the name its server gives it. Only when two servers have a tool of the same name
    are those tools renamed `<server name>_<tool>`: an agent cannot have two tools of one name, and
    this does not touch the names that are fine. Returns the tools and, per server (by name, else
    by label), {name on the server: name in the session}, for the `{{tool:...}}` of the prompts.
    """
    from strands.tools.mcp.mcp_agent_tool import MCPAgentTool

    owners: dict[str, list[McpServer]] = {}
    for server, tools in zip(servers, listed, strict=True):
        assert isinstance(tools, list)
        for tool in tools:
            owners.setdefault(str(tool.tool_name), []).append(server)
    for name, who in owners.items():
        unnamed = [s.label for s in who if not s.name]
        if len(who) > 1 and unnamed:
            raise ChatError(
                f"L'outil {name!r} est proposé par plusieurs serveurs MCP ({', '.join(unnamed)} "
                "et d'autres) et ils n'ont pas de nom pour le distinguer : "
                "--mcp-url NOM=URL ou --mcp-command NOM=COMMANDE"
            )

    renamed: list[Any] = []
    names: dict[str, dict[str, str]] = {}
    for server, tools in zip(servers, listed, strict=True):
        mapping = names.setdefault(server.name or server.label, {})
        for tool in tools:
            original = str(tool.tool_name)
            if len(owners[original]) > 1:
                final = f"{server.name}_{original}"
                tool = MCPAgentTool(
                    tool.mcp_tool, tool.mcp_client, name_override=final, timeout=tool.timeout
                )
            else:
                final = original
            mapping[original] = final
            renamed.append(tool)
    finals = [str(t.tool_name) for t in renamed]
    for final in set(finals):
        if finals.count(final) > 1:
            raise ChatError(f"Deux outils s'appellent {final!r} dans cette session")
    return renamed, names


def _is_max_tokens(exc: Exception) -> bool:
    """True when the model stopped because it reached the maximum length of its reply."""
    from strands.types.exceptions import MaxTokensReachedException

    return isinstance(exc, MaxTokensReachedException)


class ChatAgent:
    def __init__(
        self,
        settings: ChatSettings,
        *,
        model: Any | None = None,
        mcp_client: Any | list[Any] | None = None,
        now: Callable[[], datetime] | None = None,
        on_event: Callable[[TraceEvent], None] | None = None,
    ) -> None:
        self._settings = settings
        # Optional trace callback. The core never prints: the caller decides what to do with it.
        self.on_event = on_event
        self._trace_state: Any = None
        self._model = model
        # One client per MCP server, in the order of `settings.servers`.
        self._mcps: list[Any] = (
            []
            if mcp_client is None
            else list(mcp_client)
            if isinstance(mcp_client, list)
            else [mcp_client]
        )
        self._now = now or (lambda: datetime.now(settings.timezone))
        self._tools: list[Any] = []
        # server (name, else label) -> {name of a tool on the server: name in this session}
        self._tool_names: dict[str, dict[str, str]] = {}
        self._agent: Any = None
        self._prompt_text = read_prompt(settings.prompt_file)
        self._pending: dict[str, PendingApproval] = {}
        self._started = False
        self._server_log: TextIO | None = None

    # --- lifecycle ---------------------------------------------------------------------------

    async def start(self) -> None:
        """Connect to the MCP server and load its tools."""
        if self._started:
            return
        require_agent_deps()
        servers = self._settings.servers
        if not self._mcps:
            if any(server.command for server in servers):
                self._server_log = _open_server_log(self._settings.mcp_log)
            self._mcps = [build_mcp_client(server, self._server_log) for server in servers]
        elif len(self._mcps) != len(servers):
            raise ChatError("Le nombre de clients MCP ne correspond pas aux serveurs configurés")

        async def connect(server: McpServer, client: Any) -> list[Any]:
            try:
                await asyncio.to_thread(client.start)
                return list(await asyncio.to_thread(client.list_tools_sync))
            except Exception as exc:
                raise ChatError(
                    f"Serveur MCP injoignable : {server.label} ({type(exc).__name__})"
                ) from None

        async def make_model() -> None:
            if self._model is None:
                self._model = await asyncio.to_thread(build_model, self._settings)

        # Every server starts at the same time: a stdio server takes about a second to boot.
        # The model (its client library is slow to import) is built meanwhile, not before.
        *results, model_outcome = await asyncio.gather(
            *(connect(s, c) for s, c in zip(servers, self._mcps, strict=True)),
            make_model(),
            return_exceptions=True,
        )
        failed = next((r for r in [*results, model_outcome] if isinstance(r, BaseException)), None)
        if failed is not None:
            await self._stop_quietly()
            raise failed
        try:
            tools, self._tool_names = _name_tools(servers, results)
        except ChatError:
            await self._stop_quietly()
            raise
        if self._settings.read_only:
            tools = [t for t in tools if is_read_only(t)]
        self._tools = tools
        self._started = True
        self._new_agent()

    async def close(self) -> None:
        self._started = False
        await self._stop_quietly()

    async def _stop_quietly(self) -> None:
        async def stop(client: Any) -> None:
            try:
                await asyncio.to_thread(client.stop, None, None, None)
            except Exception as exc:  # shutting down must never raise
                log.debug("mcp stop failed: %s", type(exc).__name__)

        # All at once: each stdio server takes a few hundred milliseconds to say goodbye.
        await asyncio.gather(*(stop(client) for client in self._mcps))
        if self._server_log is not None:
            self._server_log.close()
            self._server_log = None

    async def __aenter__(self) -> ChatAgent:
        await self.start()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    # --- conversation --------------------------------------------------------------------------

    @property
    def tool_names(self) -> list[str]:
        return sorted(getattr(t, "tool_name", str(t)) for t in self._tools)

    @property
    def system_prompt(self) -> str:
        """The prompt as the model sees it (placeholders filled in)."""
        return render_prompt(self._prompt_text, self._now(), self._tool_name)

    def _tool_name(self, server: str | None, name: str) -> str:
        """The name a tool has in this session (see `render_prompt`). Unknown: the name as given."""
        if server is not None:
            return self._tool_names.get(server, {}).get(name, name)
        found = {m[name] for m in self._tool_names.values() if name in m}
        return next(iter(found)) if len(found) == 1 else name

    @property
    def pending_approvals(self) -> list[PendingApproval]:
        return list(self._pending.values())

    def _new_agent(self) -> None:
        from strands import Agent

        from .approval import ApprovalHook

        hooks: list[Any] = [ApprovalHook(self._settings.approval)]
        self._trace_state = None
        if self.on_event is not None:
            from .trace_hook import TraceHook, TraceState

            self._trace_state = TraceState()
            hooks.append(TraceHook(self.on_event, self._trace_state))
        self._agent = Agent(
            model=self._model,
            tools=self._tools,
            system_prompt=self.system_prompt,
            hooks=hooks,
            callback_handler=None,
        )
        self._pending = {}

    def _emit(self, event: TraceEvent) -> None:
        if self.on_event is not None:
            self.on_event(event)

    @property
    def _step(self) -> int:
        return self._trace_state.step if self._trace_state is not None else 0

    def reset(self) -> None:
        """Forget the conversation (and any approval waiting for an answer)."""
        self._require_started()
        self._new_agent()

    def set_prompt(self, path: str | Path) -> None:
        """Use another prompt file. The conversation starts again from scratch."""
        self._require_started()
        self._prompt_text = read_prompt(Path(path))
        self._new_agent()

    async def ask(self, text: str) -> Turn:
        self._require_started()
        if self._pending:
            raise ChatError("Des approbations sont en attente : répondez-y avant de continuer")
        if not text.strip():
            raise ChatError("Message vide")
        if self._trace_state is not None:
            self._trace_state.new_question()
        return await self._run(text)

    async def resolve(self, decisions: Mapping[str, bool]) -> Turn:
        """Answer the pending approvals: {approval id: True (approve) or False (refuse)}."""
        self._require_started()
        if not self._pending:
            raise ChatError("Aucune approbation en attente")
        missing = set(self._pending) - set(decisions)
        if missing:
            raise ChatError("Il manque une réponse pour chaque approbation en attente")
        responses = [
            {
                "interruptResponse": {
                    "interruptId": approval_id,
                    "response": "y" if decisions[approval_id] is True else "n",
                }
            }
            for approval_id in self._pending
        ]
        for approval_id, approval in self._pending.items():
            self._emit(
                TraceEvent(
                    APPROVAL_ANSWERED,
                    self._step,
                    tool=approval.tool,
                    ok=decisions[approval_id] is True,
                )
            )
        self._pending = {}
        return await self._run(responses)

    async def _run(self, payload: Any) -> Turn:
        try:
            result = await self._agent.invoke_async(payload)
        except Exception as exc:
            if _is_max_tokens(exc):
                limit = self._settings.max_tokens
                raise ChatError(
                    f"La réponse du modèle a dépassé la limite de {limit} tokens (un modèle qui "
                    "raisonne en consomme aussi). Relancez avec un plafond plus grand : "
                    f"--max-tokens {limit * 2} ou LLM_MAX_TOKENS={limit * 2}."
                ) from None
            raise ChatError(
                f"Échec de l'appel au LLM ou à un outil ({type(exc).__name__})"
            ) from None
        if getattr(result, "stop_reason", None) == "interrupt":
            approvals = [
                PendingApproval(
                    id=i.id,
                    tool=str((i.reason or {}).get("tool", "?")),
                    arguments=dict((i.reason or {}).get("arguments") or {}),
                )
                for i in (result.interrupts or [])
            ]
            self._pending = {a.id: a for a in approvals}
            for a in approvals:
                self._emit(
                    TraceEvent(APPROVAL_ASKED, self._step, tool=a.tool, arguments=a.arguments)
                )
            return Turn(approvals=approvals)
        return Turn(text=str(result).strip())

    def _require_started(self) -> None:
        if not self._started:
            raise ChatError("L'agent n'est pas démarré")
