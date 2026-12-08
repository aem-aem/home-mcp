"""Device listing and name/id resolution. Always uses the live device list."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import tzinfo
from typing import Any

from ..errors import AmbiguousDeviceError, DeviceNotFoundError, UnsupportedDeviceError
from ..format import parse_history_stamp
from ..portal import endpoints
from ..portal.client import PortalClient
from ..portal.models import DeviceInfo, parse_list


class DeviceService:
    """Lists and resolves devices.

    The device list rarely changes, so READ tools may reuse it for `cache_seconds`. WRITE tools
    always ask for a fresh list (`fresh=True`): a write must never target a device whose id has
    changed since the list was read (it did change when the test phone was replaced).
    """

    def __init__(
        self,
        client: PortalClient,
        tz: tzinfo,
        cache_seconds: float = 0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._tz = tz
        self._ttl = max(0.0, cache_seconds)
        self._clock = clock
        self._cached: tuple[float, list[DeviceInfo]] | None = None

    def forget(self) -> None:
        self._cached = None

    async def list_raw(self, *, fresh: bool = False) -> list[DeviceInfo]:
        if not fresh and self._cached is not None and self._clock() - self._cached[0] < self._ttl:
            return self._cached[1]
        data = await self._client.get(endpoints.DEVICES)
        devices = parse_list(DeviceInfo, data, endpoints.DEVICES)
        self._cached = (self._clock(), devices)
        return devices

    async def list_devices(self) -> list[dict[str, Any]]:
        return [self.describe(d) for d in await self.list_raw()]

    def describe(self, device: DeviceInfo) -> dict[str, Any]:
        last = parse_history_stamp(device.last_history, self._tz)
        return {
            "id": device.device_id,
            "name": device.device_name,
            "type": "android" if device.is_android else "windows",
            "manufacturer": device.manufacturer.replace("|", " "),
            "version": device.version_info.replace("|", " / "),
            "last_sync": last.isoformat() if last else None,
        }

    async def resolve(
        self, query: str | None, *, android_only: bool = True, fresh: bool = False
    ) -> DeviceInfo:
        """Pick one device by id or case-insensitive name; never guess.

        With a cached list, a failure (unknown or ambiguous name) is retried once on a fresh list
        before being reported, so a device added or renamed a moment ago is still found.
        """
        used_cache = not fresh and self._cached is not None and self._ttl > 0
        try:
            return self._pick(await self.list_raw(fresh=fresh), query, android_only)
        except (DeviceNotFoundError, AmbiguousDeviceError):
            if not used_cache:
                raise
        return self._pick(await self.list_raw(fresh=True), query, android_only)

    @staticmethod
    def _pick(devices: list[DeviceInfo], query: str | None, android_only: bool) -> DeviceInfo:
        names = [d.device_name or d.device_id for d in devices]

        if query is None or not query.strip():
            if len(devices) == 1:
                chosen = devices[0]
            elif not devices:
                raise DeviceNotFoundError("(aucun)", [])
            else:
                raise AmbiguousDeviceError(None, names)
        else:
            q = query.strip()
            by_id = [d for d in devices if d.device_id == q]
            matches = by_id or [d for d in devices if d.device_name.casefold() == q.casefold()]
            if not matches:
                raise DeviceNotFoundError(q, names)
            if len(matches) > 1:
                raise AmbiguousDeviceError(q, [f"{d.device_name} ({d.device_id})" for d in matches])
            chosen = matches[0]

        if android_only and not chosen.is_android:
            raise UnsupportedDeviceError(chosen.device_name or chosen.device_id)
        return chosen
