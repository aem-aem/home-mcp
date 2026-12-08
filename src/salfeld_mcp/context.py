"""Wiring: one AppContext holds the settings, the portal client and the services."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime

from .config import Settings
from .portal.client import PortalClient
from .safety.audit import AuditLog
from .safety.write_gate import WriteGate
from .services.actions import ActionService
from .services.devices import DeviceService
from .services.limits import LimitsService
from .services.reports import ReportService
from .services.rules import RulesService
from .services.status import StatusService


@dataclass
class AppContext:
    settings: Settings
    client: PortalClient
    devices: DeviceService
    status: StatusService
    reports: ReportService
    rules: RulesService
    limits: LimitsService
    gate: WriteGate
    actions: ActionService
    now: Callable[[], datetime]

    @classmethod
    def create(
        cls,
        settings: Settings,
        client: PortalClient | None = None,
        now: Callable[[], datetime] | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> AppContext:
        clock = now or (lambda: datetime.now(settings.timezone))
        portal = client or PortalClient(settings)
        status = StatusService(portal, settings.timezone, clock)
        return cls(
            settings=settings,
            client=portal,
            devices=DeviceService(portal, settings.timezone, settings.device_cache_seconds),
            status=status,
            reports=ReportService(portal),
            rules=RulesService(portal),
            limits=LimitsService(portal),
            gate=WriteGate(AuditLog(settings.audit_log), clock),
            actions=ActionService(portal, status, sleep or asyncio.sleep),
            now=clock,
        )
