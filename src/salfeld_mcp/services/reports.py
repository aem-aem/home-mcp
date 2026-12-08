"""Usage reports: period totals, per-app usage, days with data, activity history."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from ..format import duration
from ..portal import endpoints
from ..portal.client import PortalClient
from ..portal.codes import LOG_KIND_APP, LOG_KIND_TOTAL_LOCAL, LOG_KIND_WEB
from ..portal.models import DeviceInfo, PeriodTotals, UsageReport, parse_model
from ..safety.validation import clamp_limit

# The web client asks for up to 500 history rows ("howMany"); we do the same.
HISTORY_ROWS = 500
_DATE_ROW = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ReportService:
    def __init__(self, client: PortalClient) -> None:
        self._client = client

    async def totals(self, device: DeviceInfo, d_from: date, d_to: date) -> dict[str, Any]:
        path = endpoints.total_period(d_from, d_to)
        data = await self._client.get(path, device_id=device.device_id)
        t = parse_model(PeriodTotals, data, "cbusage/totaltimesperiod")
        return {
            "device": device.device_name,
            "from": d_from.isoformat(),
            "to": d_to.isoformat(),
            "total_device": duration(t.total_device),
            "total_allowed_plus": duration(t.total_allowed_plus),
            "total_roaming": duration(t.total_roaming) if t.has_roaming else None,
        }

    async def usage_dates(self, device: DeviceInfo) -> dict[str, Any]:
        data = await self._client.get(endpoints.USAGE_DATES, device_id=device.device_id)
        dates = sorted((d for d in (data or []) if isinstance(d, str)), reverse=True)
        return {"device": device.device_name, "dates": dates, "count": len(dates)}

    async def _report(self, device: DeviceInfo, d_from: date, d_to: date) -> UsageReport:
        path = endpoints.usage_by_dates(d_from, d_to, HISTORY_ROWS)
        data = await self._client.get(path, device_id=device.device_id)
        return parse_model(UsageReport, data, "cbusage/bydatesall")

    async def app_usage(
        self, device: DeviceInfo, d_from: date, d_to: date, limit: int | None = None
    ) -> dict[str, Any]:
        cap = clamp_limit(limit)
        report = await self._report(device, d_from, d_to)
        apps: list[dict[str, Any]] = []
        websites: list[dict[str, Any]] = []
        day_totals: list[dict[str, Any]] = []
        other: list[dict[str, Any]] = []
        for row in report.logs:
            item = {
                "name": row.entry,
                "package": row.pkg_name or None,
                "time": row.period,
                # The portal scales this against the most used entry (top = 100), not the total.
                "relative_to_top_percent": row.percent,
                "kind_code": row.kind,
            }
            kind = row.kind
            if kind == LOG_KIND_TOTAL_LOCAL:
                continue
            if kind == LOG_KIND_APP:
                apps.append(item)
            elif kind in LOG_KIND_WEB:
                websites.append(item)
            elif not row.pkg_name and _DATE_ROW.match(row.entry):
                day_totals.append({"date": row.entry, "time": row.period})
            else:
                other.append(item)
        truncated = any(len(rows) > cap for rows in (apps, websites, other))
        return {
            "device": device.device_name,
            "from": d_from.isoformat(),
            "to": d_to.isoformat(),
            "apps": apps[:cap],
            "websites": websites[:cap],
            "daily_totals": day_totals,
            "other": other[:cap],
            "truncated": truncated,
            "no_data": report.no_data,
        }

    async def activity_history(
        self, device: DeviceInfo, d_from: date, d_to: date, limit: int | None = None
    ) -> dict[str, Any]:
        cap = clamp_limit(limit)
        report = await self._report(device, d_from, d_to)
        entries = report.history
        return {
            "device": device.device_name,
            "from": d_from.isoformat(),
            "to": d_to.isoformat(),
            "available": {
                "apps": report.has_program_history,
                "websites": report.has_web_history,
                "blocked": report.has_blocked_history,
                "portal": report.has_portal_history,
            },
            "entries": entries[:cap],
            "total_entries": len(entries),
            "truncated": len(entries) > cap,
        }
