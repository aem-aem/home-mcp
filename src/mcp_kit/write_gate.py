"""Every write goes through here: preview first, apply only with confirm=true, then re-read."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from .audit import AuditLog

log = logging.getLogger("mcp_kit.write")

PENDING_MESSAGE = (
    "Le portail a enregistré la demande, mais l'appareil ne l'a pas encore appliquée : "
    "il le fera à sa prochaine synchronisation (il est peut-être hors ligne)."
)


class Target(Protocol):
    """What is being changed: a child's device, a water heater... Only its id and name show."""

    @property
    def device_id(self) -> str: ...

    @property
    def device_name(self) -> str: ...


@dataclass
class Plan:
    """What a write tool wants to do. Built by the tool, executed by the gate."""

    summary: str  # one sentence, human readable
    before: Any  # current value (JSON-able)
    after: Any  # value expected once applied
    apply: Callable[[], Awaitable[None]]
    read_state: Callable[[], Awaitable[Any]]  # re-read the same value after applying
    details: dict[str, Any] = field(default_factory=dict)  # e.g. resolved absolute time
    matches: Callable[[Any, Any], bool] = lambda actual, expected: actual == expected


class WriteGate:
    def __init__(self, audit: AuditLog, now: Callable[[], datetime]) -> None:
        self._audit = audit
        self._now = now

    async def run(
        self,
        *,
        tool: str,
        device: Target,
        args: dict[str, Any],
        confirm: bool,
        plan: Plan,
    ) -> dict[str, Any]:
        base = {"device": {"id": device.device_id, "name": device.device_name}}

        if confirm is not True:
            # Preview: nothing has been changed, nothing is audited.
            return {
                "status": "preview",
                "confirmation_required": True,
                **base,
                "change": plan.summary,
                "before": plan.before,
                "after": plan.after,
                "details": plan.details,
                "how_to_confirm": "Relancer le même appel avec confirm=true pour appliquer.",
            }

        record: dict[str, Any] = {
            "ts": self._now().isoformat(),
            "tool": tool,
            "device_id": device.device_id,
            "device_name": device.device_name,
            "args": args,
            "before": plan.before,
        }
        try:
            await plan.apply()
        except Exception as exc:
            record.update(result="error", error=f"{type(exc).__name__}: {exc}")
            await self._audit.append(record)
            raise

        actual: Any = None
        read_back_ok = True
        try:
            actual = await plan.read_state()
        except Exception as exc:  # the write happened; do not report it as failed
            read_back_ok = False
            log.warning("read-back after %s failed: %s", tool, type(exc).__name__)
        pending = (not read_back_ok) or not plan.matches(actual, plan.after)

        record.update(result="ok", after=actual if read_back_ok else None, pending_sync=pending)
        await self._audit.append(record)
        return {
            "status": "applied",
            **base,
            "change": plan.summary,
            "before": plan.before,
            "after": actual if read_back_ok else None,
            "expected": plan.after,
            "pending_sync": pending,
            "message": PENDING_MESSAGE if pending else "Modification appliquée.",
        }
