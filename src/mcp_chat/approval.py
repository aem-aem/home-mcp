"""The Strands hook that pauses the agent before a tool call that needs a human yes."""

from __future__ import annotations

from typing import Any

from strands.hooks import BeforeToolCallEvent, HookProvider, HookRegistry

from .answers import is_yes
from .config import APPROVAL_POLICIES
from .policy import needs_approval

INTERRUPT_NAME = "mcp-chat-approval"


class ApprovalHook(HookProvider):
    """Pause the agent before a gated tool call. One answer covers one call only."""

    def __init__(self, policy: str) -> None:
        if policy not in APPROVAL_POLICIES:
            raise ValueError(f"unknown approval policy: {policy}")
        self.policy = policy

    def register_hooks(self, registry: HookRegistry, **kwargs: Any) -> None:
        registry.add_callback(BeforeToolCallEvent, self._check)

    def _check(self, event: BeforeToolCallEvent) -> None:
        tool = event.selected_tool
        if tool is None:  # unknown tool: Strands reports the error, nothing can run
            return
        arguments = event.tool_use.get("input") or {}
        if not isinstance(arguments, dict) or not needs_approval(self.policy, tool, arguments):
            return
        # The interrupt id contains the tool-use id, so a "yes" is bound to this single call.
        answer = event.interrupt(
            INTERRUPT_NAME, reason={"tool": event.tool_use["name"], "arguments": arguments}
        )
        if not is_yes(answer):
            event.cancel_tool = (
                "L'utilisateur a refusé cette action : elle n'a pas été exécutée. "
                "Ne la retente pas sans demande explicite."
            )
