"""The two tools. `set_manual_mode` is registered only when ARISTON_READ_ONLY is not set."""

from __future__ import annotations

import logging
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from mcp_kit.tooling import READ_ONLY, make_safe_tool, write_annotations

from .client import API_LOGGER
from .context import AppContext

log = logging.getLogger("ariston_mcp.tools")
safe_tool = make_safe_tool(log, logging.getLogger(API_LOGGER))

ConfirmArg = Annotated[
    bool,
    Field(
        description="Must be true to apply the change. Without it, only a preview is returned "
        "and nothing is modified."
    ),
]


def register_read_tools(server: MCPServer, app: AppContext) -> None:
    @server.tool(annotations=READ_ONLY)
    @safe_tool
    async def get_status() -> dict:
        """Water heater state: mode (MANUAL, PROGRAM, NIGHT or unknown, with the raw code),
        whether it is heating right now, and how many showers of hot water are ready."""
        return await app.service.status()


def register_write_tools(server: MCPServer, app: AppContext) -> None:
    @server.tool(annotations=write_annotations(idempotent=True))
    @safe_tool
    async def set_manual_mode(
        showers: Annotated[
            int,
            Field(
                description="Number of showers to heat water for, from 1 to the maximum of the "
                "water heater (reported in the error message when exceeded)."
            ),
        ],
        confirm: ConfirmArg = False,
    ) -> dict:
        """Put the water heater in MANUAL mode and set the number of showers to heat for.

        It stays in manual mode until someone puts it back in program mode, and heating more
        showers uses more energy. WRITE TOOL: call once without confirm to preview, then with
        confirm=true to apply. Nothing is written when the heater already is in that state.
        """
        plan, state = await app.service.plan_manual_mode(showers)
        if plan is None:
            return {
                "status": "unchanged",
                "message": "Déjà en mode manuel pour ce nombre de douches : rien à modifier.",
                "state": state,
            }
        return await app.gate.run(
            tool="set_manual_mode",
            device=await app.service.heater(),
            args={"showers": showers},
            confirm=confirm,
            plan=plan,
        )
