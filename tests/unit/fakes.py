"""Test doubles."""

from __future__ import annotations

from typing import Any


class FakeClient:
    """Stands in for PortalClient: maps (METHOD, path) to a canned payload and records calls."""

    def __init__(self, routes: dict[tuple[str, str], Any] | None = None) -> None:
        self.routes = routes or {}
        self.calls: list[tuple[str, str, dict[str, Any] | None, str | None]] = []
        self.closed = False

    async def get(self, path, *, device_id=None, params=None):
        self.calls.append(("GET", path, None, device_id))
        return self._answer("GET", path)

    async def post(self, path, body, *, device_id=None):
        self.calls.append(("POST", path, body, device_id))
        return self._answer("POST", path)

    def _answer(self, method, path):
        value = self.routes[(method, path)]
        if isinstance(value, Exception):
            raise value
        return value

    async def aclose(self):
        self.closed = True

    def writes(self):
        return [c for c in self.calls if c[0] == "POST" and c[1] != "cbsync/v2/statusinfo"]


def device(device_id="dev-1", name="Test", device_type=30, last="2026-11-28-17-23-02"):
    return {
        "deviceId": device_id,
        "deviceType": device_type,
        "deviceName": name,
        "versionInfo": "3.1.1489|Android 8.0",
        "manufacturer": "PRA-LX1|HUAWEI",
        "lastHistory": last,
        "lastUser": "",
        "users": [],
    }


STATUS = {
    "totalSecondsToday": 3900,
    "totalDayRemaining": 7200,
    "extTime": 15,
    "untilAction": 0,
    "untilDateTime": "2017-01-01 00:00:00",
    "lastAppName": "Al-Azan",
    "lastPkgName": "com.github.meypod.al_azan",
    "isInUse": False,
    "battery": 78,
    "licDays": 28,
    "licTrial": True,
    "licenceIssue": False,
    "lastAzDateTime": "2026-11-28 17:23:02",
}
