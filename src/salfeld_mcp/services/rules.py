"""Rules currently active: app access levels, Allowed PLUS, web list."""

from __future__ import annotations

from typing import Any

from ..errors import ValidationError
from ..portal import endpoints
from ..portal.client import PortalClient
from ..portal.codes import AccessLevel, access_level, kind_name, opt_type_name
from ..portal.models import AllowedPlusEntry, AppEntry, DeviceInfo, parse_list
from ..safety.validation import clamp_limit

_FILTERABLE = {level.value for level in AccessLevel}


def parse_access_filter(value: str | None) -> AccessLevel | None:
    if value is None or not value.strip():
        return None
    key = value.strip().lower()
    if key not in _FILTERABLE:
        allowed = ", ".join(sorted(_FILTERABLE))
        raise ValidationError(f"access_level inconnu : {value!r}. Valeurs possibles : {allowed}")
    return AccessLevel(key)


def _describe(entry: AppEntry) -> dict[str, Any]:
    level = access_level(entry.kind)
    return {
        "name": entry.entry,
        "id": entry.details or None,  # package name for apps, empty for web entries
        "access_level": level.value,
        "option": opt_type_name(entry.opt_type) if level is AccessLevel.ALLOWED_PLUS else None,
        "kind_code": entry.kind,
        "kind_name": kind_name(entry.kind),
        "added_on": entry.install_date,
    }


class RulesService:
    def __init__(self, client: PortalClient) -> None:
        self._client = client

    async def _entries(self, device: DeviceInfo, path: str) -> list[AppEntry]:
        data = await self._client.get(path, device_id=device.device_id)
        return parse_list(AppEntry, data, path)

    @staticmethod
    def _filter_and_cap(
        rows: list[dict[str, Any]],
        level: AccessLevel | None,
        name_contains: str | None,
        limit: int | None,
    ) -> dict[str, Any]:
        cap = clamp_limit(limit)
        if level is not None:
            rows = [r for r in rows if r["access_level"] == level.value]
        if name_contains and name_contains.strip():
            needle = name_contains.strip().casefold()
            rows = [
                r
                for r in rows
                if needle in r["name"].casefold() or needle in (r["id"] or "").casefold()
            ]
        rows = sorted(rows, key=lambda r: r["name"].casefold())
        return {"total": len(rows), "items": rows[:cap], "truncated": len(rows) > cap}

    async def list_apps(
        self,
        device: DeviceInfo,
        access_level_filter: str | None = None,
        name_contains: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        level = parse_access_filter(access_level_filter)
        rows = [_describe(e) for e in await self._entries(device, endpoints.APP_LIST)]
        return {
            "device": device.device_name,
            **self._filter_and_cap(rows, level, name_contains, limit),
        }

    async def list_web_list(
        self,
        device: DeviceInfo,
        access_level_filter: str | None = None,
        name_contains: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        level = parse_access_filter(access_level_filter)
        rows = [_describe(e) for e in await self._entries(device, endpoints.WEB_LIST)]
        return {
            "device": device.device_name,
            **self._filter_and_cap(rows, level, name_contains, limit),
        }

    async def list_allowed_plus(self, device: DeviceInfo) -> dict[str, Any]:
        data = await self._client.get(endpoints.ALLOWED_PLUS, device_id=device.device_id)
        entries = parse_list(AllowedPlusEntry, data, endpoints.ALLOWED_PLUS)
        items = [
            {
                "name": e.entry,
                "id": e.details or None,
                "type": "website" if e.is_web else "app",
                "option": opt_type_name(e.opt_type),
            }
            for e in entries
        ]
        items.sort(key=lambda r: r["name"].casefold())
        return {"device": device.device_name, "total": len(items), "items": items}
