"""Device status: usage today, remaining time, restrictions, licence."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, tzinfo
from typing import Any

from ..format import duration, is_stale, normalize_until, parse_portal_time
from ..portal import endpoints
from ..portal.client import PortalClient
from ..portal.codes import RestrictionState, restriction_state
from ..portal.models import DeviceInfo, StatusInfo, parse_model


class StatusService:
    def __init__(self, client: PortalClient, tz: tzinfo, now: Callable[[], datetime]) -> None:
        self._client = client
        self._tz = tz
        self._now = now

    @property
    def tz(self) -> tzinfo:
        return self._tz

    async def fetch_raw(self, device: DeviceInfo) -> StatusInfo:
        data = await self._client.post(
            endpoints.STATUS_INFO,
            endpoints.status_body(self._now()),
            device_id=device.device_id,
        )
        return parse_model(StatusInfo, data, endpoints.STATUS_INFO)

    async def get_status(self, device: DeviceInfo) -> dict[str, Any]:
        s = await self.fetch_raw(device)
        now = self._now()
        state = restriction_state(s.until_action)
        # After a cancel or an expiry the portal keeps the old end time: ignore it unless a
        # restriction is active.
        until = None
        if state is not RestrictionState.NONE:
            until = normalize_until(s.until_date_time, self._tz)
        last_sync = parse_portal_time(s.last_sync, self._tz)
        return {
            "device": {"id": device.device_id, "name": device.device_name},
            "used_today": duration(s.total_seconds_today),
            "remaining_today": duration(s.total_day_remaining),
            "extension_minutes": s.ext_time,
            "restriction": {
                "state": state.value,
                "until": until.isoformat() if until else None,
                "raw_code": s.until_action,
            },
            "last_app": {"name": s.last_app_name, "package": s.last_pkg_name},
            "in_use": s.is_in_use,
            "battery_percent": s.battery,
            "last_sync": last_sync.isoformat() if last_sync else None,
            "stale": is_stale(last_sync, now),
            "licence": {
                "days_left": s.lic_days,
                "trial": s.lic_trial,
                "issue": s.licence_issue,
            },
        }
