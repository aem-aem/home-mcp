"""The four tools. The two write tools are registered only when TAPO_READ_ONLY is not set."""

from __future__ import annotations

import logging
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from mcp_kit.tooling import READ_ONLY, make_safe_tool, write_annotations

from .client import API_LOGGER
from .context import AppContext
from .service import MAX_MINUTES, parse_minutes, parse_state

log = logging.getLogger("tapo_mcp.tools")
safe_tool = make_safe_tool(log, logging.getLogger(API_LOGGER))

ConfirmArg = Annotated[
    bool,
    Field(
        description="Must be true to apply the change. Without it, only a preview is returned "
        "and nothing is modified."
    ),
]
StateArg = Annotated[str, Field(description='"on" or "off".')]


def register_read_tools(server: MCPServer, app: AppContext) -> None:
    @server.tool(annotations=READ_ONLY)
    @safe_tool
    async def get_status() -> dict[str, Any]:
        """State of the smart plug: its name, whether it is online, whether it is on, and the
        timer in progress if any (state it will switch to, minutes left, local time)."""
        return await app.service.status()

    @server.tool(annotations=READ_ONLY)
    @safe_tool
    async def get_timer() -> dict[str, Any]:
        """The timer set on the plug, if any: the state it will switch to ("on" or "off"), the
        minutes left and the local time at which it fires. Does not read whether the plug is on."""
        return await app.service.timer()


def register_write_tools(server: MCPServer, app: AppContext) -> None:
    @server.tool(annotations=write_annotations(idempotent=True))
    @safe_tool
    async def set_status(state: StateArg, confirm: ConfirmArg = False) -> dict[str, Any]:
        """Turn the smart plug on or off. WRITE TOOL: call once without confirm to preview, then
        with confirm=true to apply. Nothing is sent when the plug is already in that state or
        offline. A timer in progress is left alone."""
        on = parse_state(state)
        plan, current = await app.service.plan_status(on)
        if plan is None:
            return {
                "status": "unchanged",
                "message": "La prise est déjà dans cet état : rien à modifier.",
                "state": current,
            }
        return await app.gate.run(
            tool="set_status",
            device=await app.service.target(),
            args={"state": "on" if on else "off"},
            confirm=confirm,
            plan=plan,
        )

    @server.tool(annotations=write_annotations(idempotent=True))
    @safe_tool
    async def set_timer(
        state: StateArg,
        minutes: Annotated[
            int,
            Field(
                description=f"Minutes from now, 1 to {MAX_MINUTES}. In that time the plug goes to "
                "`state`. 0 cancels the timer in progress."
            ),
        ],
        confirm: ConfirmArg = False,
    ) -> dict[str, Any]:
        """Set a timer stored in the plug: in `minutes` minutes it switches to `state` ("on" or
        "off"), even if this server is stopped. It replaces any timer in progress and does not
        change the plug's present state. minutes=0 cancels the timer. WRITE TOOL: call once
        without confirm to preview, then with confirm=true to apply."""
        on = parse_state(state)
        wanted = parse_minutes(minutes)
        plan, current = await app.service.plan_timer(on, wanted)
        if plan is None:
            return {
                "status": "unchanged",
                "message": "Aucune minuterie à annuler.",
                "state": current,
            }
        return await app.gate.run(
            tool="set_timer",
            device=await app.service.target(),
            args={"state": "on" if on else "off", "minutes": wanted},
            confirm=confirm,
            plan=plan,
        )
