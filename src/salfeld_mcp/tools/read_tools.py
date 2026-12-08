"""Read-only tools (readOnlyHint=true)."""

from __future__ import annotations

from typing import Annotated

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from ..context import AppContext
from ..safety.validation import parse_date_range
from .common import READ_ONLY, JsonDict, safe_tool

DeviceArg = Annotated[
    str | None,
    Field(description="Device name or id. Optional when the account has a single device."),
]
DateFrom = Annotated[str, Field(description="First day, ISO format YYYY-MM-DD.")]
DateTo = Annotated[str, Field(description="Last day (inclusive), ISO format YYYY-MM-DD.")]
LimitArg = Annotated[int | None, Field(description="Maximum rows per list (default 100, max 500).")]
AccessFilter = Annotated[
    str | None,
    Field(
        description="Only entries with this access level: allowed, allowed_plus, time_limit, "
        "blocked, group, bonus."
    ),
]
NameFilter = Annotated[
    str | None, Field(description="Only entries whose name or id contains this text.")
]


def register(server: MCPServer, app: AppContext) -> None:
    @server.tool(annotations=READ_ONLY)
    @safe_tool
    async def list_devices() -> JsonDict:
        """List the child devices of the account (id, name, type, version, last sync)."""
        devices = await app.devices.list_devices()
        return {"devices": devices, "count": len(devices)}

    @server.tool(annotations=READ_ONLY)
    @safe_tool
    async def get_device_status(device: DeviceArg = None) -> JsonDict:
        """Today's usage and remaining time, extension, block state, last app, battery, licence."""
        target = await app.devices.resolve(device)
        return await app.status.get_status(target)

    @server.tool(annotations=READ_ONLY)
    @safe_tool
    async def get_usage_totals(
        date_from: DateFrom, date_to: DateTo, device: DeviceArg = None
    ) -> JsonDict:
        """Total device time (and Allowed PLUS time) for a date range, max 31 days."""
        start, end = parse_date_range(date_from, date_to)
        target = await app.devices.resolve(device)
        return await app.reports.totals(target, start, end)

    @server.tool(annotations=READ_ONLY)
    @safe_tool
    async def get_app_usage(
        date_from: DateFrom, date_to: DateTo, device: DeviceArg = None, limit: LimitArg = None
    ) -> JsonDict:
        """Per-app and per-website usage for a date range (time, share of total)."""
        start, end = parse_date_range(date_from, date_to)
        target = await app.devices.resolve(device)
        return await app.reports.app_usage(target, start, end, limit)

    @server.tool(annotations=READ_ONLY)
    @safe_tool
    async def get_usage_dates(device: DeviceArg = None) -> JsonDict:
        """Dates (newest first) for which the device has usage data."""
        target = await app.devices.resolve(device)
        return await app.reports.usage_dates(target)

    @server.tool(annotations=READ_ONLY)
    @safe_tool
    async def get_activity_history(
        date_from: DateFrom, date_to: DateTo, device: DeviceArg = None, limit: LimitArg = None
    ) -> JsonDict:
        """Activity history entries (apps, websites, blocked, portal) for a date range.

        `available` says which history kinds the portal holds data for; entries are returned
        as the portal sends them.
        """
        start, end = parse_date_range(date_from, date_to)
        target = await app.devices.resolve(device)
        return await app.reports.activity_history(target, start, end, limit)

    @server.tool(annotations=READ_ONLY)
    @safe_tool
    async def list_apps(
        device: DeviceArg = None,
        access_level: AccessFilter = None,
        name_contains: NameFilter = None,
        limit: LimitArg = None,
    ) -> JsonDict:
        """List installed apps with their access level (allowed, allowed_plus, blocked, ...)."""
        target = await app.devices.resolve(device)
        return await app.rules.list_apps(target, access_level, name_contains, limit)

    @server.tool(annotations=READ_ONLY)
    @safe_tool
    async def list_allowed_plus(device: DeviceArg = None) -> JsonDict:
        """Apps and websites that stay available after the device limit has expired."""
        target = await app.devices.resolve(device)
        return await app.rules.list_allowed_plus(target)

    @server.tool(annotations=READ_ONLY)
    @safe_tool
    async def list_web_list(
        device: DeviceArg = None,
        access_level: AccessFilter = None,
        name_contains: NameFilter = None,
        limit: LimitArg = None,
    ) -> JsonDict:
        """List the web list (own allowed, blocked and time-limited websites)."""
        target = await app.devices.resolve(device)
        return await app.rules.list_web_list(target, access_level, name_contains, limit)

    @server.tool(annotations=READ_ONLY)
    @safe_tool
    async def get_device_limits(device: DeviceArg = None) -> JsonDict:
        """Device limit settings: duration limits (day, week, month, per weekday) and blocked times.

        `time_limits_active` is the switch of the DURATION limits only. Blocked times are a
        separate setting: they apply whatever the value of that switch.
        """
        target = await app.devices.resolve(device)
        return await app.limits.get_limits(target)
