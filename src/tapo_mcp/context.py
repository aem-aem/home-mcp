"""Wiring: one AppContext holds the settings, the client, the service and the write gate."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime

from mcp_kit.audit import AuditLog
from mcp_kit.write_gate import WriteGate

from .client import TapoClient
from .config import Settings
from .service import TapoService


@dataclass
class AppContext:
    settings: Settings
    client: TapoClient
    service: TapoService
    gate: WriteGate

    @classmethod
    def create(
        cls,
        settings: Settings,
        client: TapoClient | None = None,
        now: Callable[[], datetime] | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> AppContext:
        clock = now or (lambda: datetime.now(settings.timezone))
        cloud = client or TapoClient(settings)
        return cls(
            settings=settings,
            client=cloud,
            service=TapoService(cloud, settings.device, clock, sleep or asyncio.sleep),
            gate=WriteGate(AuditLog(settings.audit_log), clock),
        )
