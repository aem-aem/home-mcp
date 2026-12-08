"""Wiring: one AppContext holds the settings, the client, the service and the write gate."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from mcp_kit.audit import AuditLog
from mcp_kit.write_gate import WriteGate

from .client import AristonClient
from .config import Settings
from .service import AristonService


@dataclass
class AppContext:
    settings: Settings
    client: AristonClient
    service: AristonService
    gate: WriteGate

    @classmethod
    def create(
        cls,
        settings: Settings,
        client: AristonClient | None = None,
        now: Callable[[], datetime] | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> AppContext:
        clock = now or (lambda: datetime.now(UTC).astimezone())
        portal = client or AristonClient(settings)
        return cls(
            settings=settings,
            client=portal,
            service=AristonService(portal, settings.gateway_id, sleep or asyncio.sleep),
            gate=WriteGate(AuditLog(settings.audit_log), clock),
        )
