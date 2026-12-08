"""Trace events and their one-line text form. Light module: no Strands import.

The agent core emits events through an optional callback (`ChatAgent.on_event`); it never prints.
The command line turns them into lines on stderr when `--trace` is given.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

DEFAULT_TRACE_CHARS = 300

CALL = "call"  # the model asked for a tool
RESULT = "result"  # the tool answered (or was cancelled)
APPROVAL_ASKED = "approval_asked"
APPROVAL_ANSWERED = "approval_answered"


@dataclass(frozen=True)
class TraceEvent:
    kind: str
    step: int  # model cycle number within the current question, starting at 1
    tool: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    text: str = ""
    ok: bool = True  # RESULT: the tool succeeded. APPROVAL_ANSWERED: the user approved
    seconds: float | None = None


def _shorten(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    if limit <= 0 or len(flat) <= limit:
        return flat
    return f"{flat[:limit]}… (+{len(flat) - limit} car.)"


def _json(arguments: dict[str, Any], limit: int) -> str:
    return _shorten(json.dumps(arguments, ensure_ascii=False, sort_keys=True), limit)


def format_event(
    event: TraceEvent, *, limit: int = DEFAULT_TRACE_CHARS, secrets: Iterable[str] = ()
) -> str:
    """One readable line. Known secret values are masked. `limit` 0 means no shortening."""
    head = f"[tour {event.step}]"
    if event.kind == CALL:
        line = f"{head} → outil {event.tool} {_json(event.arguments, limit)}"
    elif event.kind == RESULT:
        status = "ok" if event.ok else "ERREUR"
        timing = f", {event.seconds:.1f} s" if event.seconds is not None else ""
        line = (
            f"{head} ← {event.tool} [{status}{timing}] "
            f"({len(event.text)} car.) {_shorten(event.text, limit)}"
        )
    elif event.kind == APPROVAL_ASKED:
        line = f"{head} ✋ accord demandé : {event.tool} {_json(event.arguments, limit)}"
    elif event.kind == APPROVAL_ANSWERED:
        line = f"{head} {'✔ accordé' if event.ok else '✘ refusé'} : {event.tool}"
    else:
        line = f"{head} {event.kind} {event.tool} {event.text}"
    for secret in sorted((s for s in secrets if s and len(s) >= 3), key=len, reverse=True):
        line = line.replace(secret, "***")
    return line.rstrip()
