"""Strands hook that reports model cycles and tool calls as trace events."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from strands.hooks import (
    AfterToolCallEvent,
    BeforeModelCallEvent,
    BeforeToolCallEvent,
    HookProvider,
    HookRegistry,
)

from .trace import CALL, RESULT, TraceEvent


class TraceState:
    """Shared by the hook and the agent core: the cycle number and the calls already shown."""

    def __init__(self) -> None:
        self.step = 0
        self._shown: set[str] = set()

    def new_question(self) -> None:
        self.step = 0
        self._shown = set()

    def first_time(self, tool_use_id: str) -> bool:
        """A call waiting for approval fires BeforeToolCallEvent again on resume: show it once."""
        if tool_use_id in self._shown:
            return False
        self._shown.add(tool_use_id)
        return True


def result_text(result: Any) -> str:
    """The text of a tool result, whatever its content blocks are."""
    parts = []
    for block in (result or {}).get("content", []) if isinstance(result, dict) else []:
        if isinstance(block, dict) and "text" in block:
            parts.append(str(block["text"]))
        elif isinstance(block, dict) and "json" in block:
            parts.append(str(block["json"]))
    return "\n".join(parts)


class TraceHook(HookProvider):
    def __init__(self, emit: Callable[[TraceEvent], None], state: TraceState) -> None:
        self._emit = emit
        self._state = state

    def register_hooks(self, registry: HookRegistry, **kwargs: Any) -> None:
        registry.add_callback(BeforeModelCallEvent, self._model)
        registry.add_callback(BeforeToolCallEvent, self._before_tool)
        registry.add_callback(AfterToolCallEvent, self._after_tool)

    def _model(self, event: BeforeModelCallEvent) -> None:
        self._state.step += 1

    def _before_tool(self, event: BeforeToolCallEvent) -> None:
        use = event.tool_use
        if not self._state.first_time(str(use.get("toolUseId", ""))):
            return
        arguments = use.get("input")
        self._emit(
            TraceEvent(
                CALL,
                self._state.step,
                tool=str(use.get("name", "?")),
                arguments=arguments if isinstance(arguments, dict) else {},
            )
        )

    def _after_tool(self, event: AfterToolCallEvent) -> None:
        result = event.result if isinstance(event.result, dict) else {}
        text = (
            event.cancel_message
            or result_text(result)
            or (f"{type(event.exception).__name__}" if event.exception else "")
        )
        ok = event.cancel_message is None and result.get("status") == "success"
        self._emit(
            TraceEvent(
                RESULT,
                self._state.step,
                tool=str(event.tool_use.get("name", "?")),
                text=text,
                ok=ok,
                seconds=event.duration if isinstance(event.duration, int | float) else None,
            )
        )
