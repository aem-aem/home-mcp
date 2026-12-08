"""The agent core. No print, no input, no command line: a CLI or a web page can sit on top."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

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


INSTALL_HINT = "Installez l'extra de l'agent : uv sync --extra agent"


def require_agent_extra() -> None:
    """Strands and the OpenAI client are optional: say how to get them instead of crashing."""
    try:
        import openai  # noqa: F401
        import strands  # noqa: F401
    except ImportError:
        raise ChatError(f"Le SDK Strands n'est pas installé. {INSTALL_HINT}") from None


def build_model(settings: ChatSettings) -> Any:
    from strands.models.openai import OpenAIModel

    return OpenAIModel(
        client_args={"api_key": settings.llm_api_key, "base_url": settings.llm_base_url},
        model_id=settings.llm_model,
        params={"temperature": settings.temperature, "max_tokens": settings.max_tokens},
    )


def build_mcp_client(server: McpServer) -> Any:
    from strands.tools.mcp import MCPClient

    headers = {"Authorization": f"Bearer {server.token}"} if server.token else None
    return MCPClient(url=server.url, headers=headers, startup_timeout=15)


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
        self._agent: Any = None
        self._prompt_text = read_prompt(settings.prompt_file)
        self._pending: dict[str, PendingApproval] = {}
        self._started = False

    # --- lifecycle ---------------------------------------------------------------------------

    async def start(self) -> None:
        """Connect to the MCP server and load its tools."""
        if self._started:
            return
        require_agent_extra()
        servers = self._settings.servers
        if not self._mcps:
            self._mcps = [build_mcp_client(server) for server in servers]
        elif len(self._mcps) != len(servers):
            raise ChatError("Le nombre de clients MCP ne correspond pas aux serveurs configurés")
        if self._model is None:
            self._model = build_model(self._settings)
        tools: list[Any] = []
        owner: dict[str, str] = {}
        for server, client in zip(servers, self._mcps, strict=True):
            try:
                await asyncio.to_thread(client.start)
                listed = list(await asyncio.to_thread(client.list_tools_sync))
            except Exception as exc:
                await self._stop_quietly()
                raise ChatError(
                    f"Serveur MCP injoignable : {server.url} ({type(exc).__name__})"
                ) from None
            for tool in listed:
                name = str(getattr(tool, "tool_name", tool))
                if name in owner:
                    await self._stop_quietly()
                    raise ChatError(
                        f"L'outil {name!r} est proposé par deux serveurs MCP "
                        f"({owner[name]} et {server.url}) : les noms d'outils doivent différer"
                    )
                owner[name] = server.url
            tools.extend(listed)
        if self._settings.read_only:
            tools = [t for t in tools if is_read_only(t)]
        self._tools = tools
        self._started = True
        self._new_agent()

    async def close(self) -> None:
        self._started = False
        await self._stop_quietly()

    async def _stop_quietly(self) -> None:
        for client in self._mcps:
            try:
                await asyncio.to_thread(client.stop, None, None, None)
            except Exception as exc:  # shutting down must never raise
                log.debug("mcp stop failed: %s", type(exc).__name__)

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
        return render_prompt(self._prompt_text, self._now())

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
