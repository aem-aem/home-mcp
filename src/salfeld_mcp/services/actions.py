"""Write operations on a device. These functions only talk to the portal: confirmation,
validation and auditing are handled by the tools and the WriteGate."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from ..errors import UnexpectedResponseError, ValidationError
from ..format import normalize_until, parse_portal_time
from ..portal import endpoints
from ..portal.client import PortalClient
from ..portal.codes import (
    ALLOWED_PLUS_KINDS,
    APP_WRITE_LEVELS,
    PROTECTED_PACKAGES,
    UNTIL_BLOCK,
    UNTIL_DISABLE,
    WEB_WRITE_LEVELS,
    AccessLevel,
    RestrictionState,
    access_level,
    restriction_state,
)
from ..portal.models import AppEntry, DeviceInfo, ExtensionInfo, parse_list, parse_model
from .status import StatusService

SYNC_POLLS = 5  # up to ~15 s in total
SYNC_POLL_INTERVAL = 3.0
EXTENSION_POLLS = 3  # up to ~6 s
EXTENSION_POLL_INTERVAL = 2.0
RESTRICTION_POLLS = 3  # up to ~6 s
RESTRICTION_POLL_INTERVAL = 2.0
WEB_POLLS = 3  # up to ~6 s
WEB_POLL_INTERVAL = 2.0
APP_POLLS = 3  # up to ~6 s
APP_POLL_INTERVAL = 2.0


class ActionService:
    def __init__(
        self,
        client: PortalClient,
        status: StatusService,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._client = client
        self._status = status
        self._sleep = sleep

    async def get_last_sync(self, device: DeviceInfo) -> str | None:
        """Time of the device's last sync, ISO in the configured timezone (None if unknown)."""
        raw = (await self._status.fetch_raw(device)).last_sync
        parsed = parse_portal_time(raw, self._status.tz)
        return parsed.isoformat() if parsed else None

    async def wait_for_sync(
        self,
        device: DeviceInfo,
        previous: str | None,
        *,
        polls: int = SYNC_POLLS,
        interval: float = SYNC_POLL_INTERVAL,
    ) -> str | None:
        """Read the last-sync time, waiting a few seconds for it to move past `previous`.

        The device answers a sync request after a moment (about a second on the test phone),
        so an immediate read would almost always look "not yet". Returns the last value read.
        """
        current = await self.get_last_sync(device)
        for _ in range(polls):
            if current is not None and current != previous:
                return current
            await self._sleep(interval)
            current = await self.get_last_sync(device)
        return current

    async def sync_now(self, device: DeviceInfo) -> None:
        """Ask the portal to make the device sync now. The response body is not used."""
        await self._client.get(endpoints.SYNC_NOW, device_id=device.device_id, expect_json=False)

    async def get_extension(self, device: DeviceInfo) -> int:
        data = await self._client.get(endpoints.EXTENSION, device_id=device.device_id)
        return parse_model(ExtensionInfo, data, endpoints.EXTENSION).ext_time

    async def wait_for_extension(
        self,
        device: DeviceInfo,
        wanted: int,
        *,
        polls: int = EXTENSION_POLLS,
        interval: float = EXTENSION_POLL_INTERVAL,
    ) -> int:
        """Read the extension, waiting a few seconds for it to reach `wanted`.

        The value read can lag behind the portal (it is the value reported for the device),
        so an immediate read is not always up to date. Returns the last value read.
        """
        current = await self.get_extension(device)
        for _ in range(polls):
            if current == wanted:
                return current
            await self._sleep(interval)
            current = await self.get_extension(device)
        return current

    async def set_extension(self, device: DeviceInfo, minutes: int) -> None:
        """Make today's extension equal to `minutes` (0 removes it) with a single POST.

        The portal REPLACES the extension, it does not add to it (confirmed on the web
        portal by the user and by live tests: 5 then 5 stays 5, 10 then 4 gives 4).
        """
        await self._post_extension(device, minutes)

    async def _post_extension(self, device: DeviceInfo, minutes: int) -> None:
        await self._client.post(
            endpoints.EXTENSION, endpoints.extension_body(minutes), device_id=device.device_id
        )

    # --- block / disable until ---------------------------------------------------------------

    async def get_restriction(self, device: DeviceInfo) -> dict[str, Any]:
        """Current block/disable state: {"state": none|blocked|disabled|unknown, "until": iso}."""
        raw = await self._status.fetch_raw(device)
        state = restriction_state(raw.until_action)
        # The portal keeps the previous end time after a cancel or an expiry (action 0), so an
        # end time only means something while a restriction is active.
        until = None
        if state is not RestrictionState.NONE:
            until = normalize_until(raw.until_date_time, self._status.tz)
        return {"state": state.value, "until": until.isoformat() if until else None}

    async def block_until(self, device: DeviceInfo, until: datetime, allow_plus_apps: bool) -> None:
        await self._set_until(device, UNTIL_BLOCK, until, allow_plus_apps)

    async def disable_until(self, device: DeviceInfo, until: datetime) -> None:
        await self._set_until(device, UNTIL_DISABLE, until, False)

    async def cancel_until(self, device: DeviceInfo) -> None:
        await self._client.post(
            endpoints.SETTINGS, endpoints.cancel_until_body(), device_id=device.device_id
        )

    async def _set_until(
        self, device: DeviceInfo, action: int, until: datetime, allow_plus_apps: bool
    ) -> None:
        body = endpoints.until_body(action, until, allow_plus_apps)
        await self._client.post(endpoints.SETTINGS, body, device_id=device.device_id)

    async def wait_for_restriction(
        self,
        device: DeviceInfo,
        expected: dict[str, Any],
        *,
        polls: int = RESTRICTION_POLLS,
        interval: float = RESTRICTION_POLL_INTERVAL,
    ) -> dict[str, Any]:
        """Read the restriction, waiting a few seconds for it to equal `expected`."""
        current = await self.get_restriction(device)
        for _ in range(polls):
            if current == expected:
                return current
            await self._sleep(interval)
            current = await self.get_restriction(device)
        return current

    # --- web list entries --------------------------------------------------------------------

    async def get_web_entry(self, device: DeviceInfo, domain: str) -> dict[str, Any] | None:
        """The entry for `domain` (case-insensitive) as {"access_level", "kind_code"}, or None."""
        data = await self._client.get(endpoints.WEB_LIST, device_id=device.device_id)
        for entry in parse_list(AppEntry, data, endpoints.WEB_LIST):
            if entry.entry.casefold() == domain.casefold():
                level = access_level(entry.kind)
                return {
                    "name": entry.entry,
                    "access_level": level.value,
                    "kind_code": entry.kind,
                    "added_on": entry.install_date,
                }
        return None

    @staticmethod
    def web_state(entry: dict[str, Any] | None) -> dict[str, Any]:
        """The comparable view of an entry: whether it exists and at which level."""
        if entry is None:
            return {"exists": False, "access_level": None}
        return {"exists": True, "access_level": entry["access_level"]}

    async def set_web_entry(
        self,
        device: DeviceInfo,
        domain: str,
        level: str,
        existing: dict[str, Any] | None = ...,  # type: ignore[assignment]
    ) -> None:
        """Create the entry or change its level. Existing entries keep all their other fields.

        `existing` is what the caller has just read (None = no such entry). Passing it avoids
        reading the list a second time inside the same confirmed call; leave it out to read it.
        """
        kind, option = WEB_WRITE_LEVELS[level]
        if existing is ...:
            existing = await self.get_web_entry(device, domain)
        if existing is None:
            item = endpoints.new_web_entry(domain, kind, option)
        else:
            current = await self._client.get(
                endpoints.web_item(existing["name"]), device_id=device.device_id
            )
            if not isinstance(current, dict) or "entry" not in current:
                raise UnexpectedResponseError(endpoints.web_item(existing["name"]), "entry")
            if existing["kind_code"] in ALLOWED_PLUS_KINDS and level == "allowed_plus":
                option = int(current.get("optBonusType", option))  # keep stop-timer / bonus
            item = endpoints.changed_web_entry(current, existing["added_on"], kind, option)
        await self._client.post(
            endpoints.WEB_LIST, [item], device_id=device.device_id, expect_json=False
        )

    async def remove_web_entry(
        self,
        device: DeviceInfo,
        domain: str,
        existing: dict[str, Any] | None = ...,  # type: ignore[assignment]
    ) -> None:
        if existing is ...:
            existing = await self.get_web_entry(device, domain)
        if existing is None:
            raise ValidationError(f"{domain} n'est pas dans la liste web")
        await self._client.delete(
            endpoints.WEB_LIST, [existing["name"]], device_id=device.device_id, expect_json=False
        )

    async def wait_for_web_entry(
        self,
        device: DeviceInfo,
        domain: str,
        expected: dict[str, Any],
        *,
        polls: int = WEB_POLLS,
        interval: float = WEB_POLL_INTERVAL,
    ) -> dict[str, Any]:
        """Read the entry's state, waiting a few seconds for it to equal `expected`."""
        current = self.web_state(await self.get_web_entry(device, domain))
        for _ in range(polls):
            if current == expected:
                return current
            await self._sleep(interval)
            current = self.web_state(await self.get_web_entry(device, domain))
        return current

    # --- app access levels -------------------------------------------------------------------

    async def find_app(self, device: DeviceInfo, query: str) -> dict[str, Any]:
        """Resolve an app by package name or displayed name (case-insensitive). Never guesses."""
        data = await self._client.get(endpoints.APP_LIST, device_id=device.device_id)
        entries = parse_list(AppEntry, data, endpoints.APP_LIST)
        q = query.strip().casefold()
        if not q:
            raise ValidationError("app est obligatoire (nom ou paquet de l'application)")
        matches = [e for e in entries if e.details.casefold() == q] or [
            e for e in entries if e.entry.casefold() == q
        ]
        if not matches:
            close = sorted(
                {e.entry for e in entries if q in e.entry.casefold() or q in e.details.casefold()}
            )[:8]
            hint = f" Noms proches : {', '.join(close)}." if close else ""
            raise ValidationError(f"Application introuvable : {query!r}.{hint}")
        if len(matches) > 1:
            names = ", ".join(f"{e.entry} ({e.details})" for e in matches)
            raise ValidationError(
                f"Plusieurs applications correspondent : {names}. Donnez le paquet."
            )
        e = matches[0]
        if e.details in PROTECTED_PACKAGES:
            raise ValidationError(
                f"{e.entry} est Child Control lui-même : son niveau d'accès est protégé"
            )
        return {
            "name": e.entry,
            "package": e.details,
            "access_level": access_level(e.kind).value,
            "kind_code": e.kind,
            "added_on": e.install_date,
        }

    async def get_app_state(self, device: DeviceInfo, app: dict[str, Any]) -> dict[str, Any]:
        """Current level of an already resolved app: {"access_level": ...}."""
        data = await self._client.get(endpoints.APP_LIST, device_id=device.device_id)
        for e in parse_list(AppEntry, data, endpoints.APP_LIST):
            if e.entry == app["name"] and e.details == app["package"]:
                return {"access_level": access_level(e.kind).value}
        raise ValidationError(f"{app['name']} n'est plus dans la liste des applications")

    async def set_app_access_level(
        self, device: DeviceInfo, app: dict[str, Any], level: str
    ) -> None:
        kind, option = APP_WRITE_LEVELS[level]
        path = endpoints.app_item(app["name"])
        current = await self._client.get(path, device_id=device.device_id)
        if not isinstance(current, dict) or "entry" not in current:
            raise UnexpectedResponseError(path, "entry")
        if current.get("description") != app["package"]:
            # Two apps can share a displayed name; never write to the wrong one.
            raise ValidationError(
                f"Le portail a renvoyé une autre application pour le nom {app['name']!r} : "
                "écriture annulée."
            )
        if app["kind_code"] in ALLOWED_PLUS_KINDS and level == "allowed_plus":
            option = int(current.get("optBonusType", option))  # keep stop-timer / bonus
        item = endpoints.changed_app_entry(current, app["added_on"], kind, option)
        await self._client.post(
            endpoints.APP_LIST, [item], device_id=device.device_id, expect_json=False
        )

    async def wait_for_app_level(
        self,
        device: DeviceInfo,
        app: dict[str, Any],
        expected: dict[str, Any],
        *,
        polls: int = APP_POLLS,
        interval: float = APP_POLL_INTERVAL,
    ) -> dict[str, Any]:
        """Read the app's level, waiting a few seconds for it to equal `expected`."""
        current = await self.get_app_state(device, app)
        for _ in range(polls):
            if current == expected:
                return current
            await self._sleep(interval)
            current = await self.get_app_state(device, app)
        return current


LEVEL_LABELS = {
    AccessLevel.ALLOWED.value: "autorisé",
    AccessLevel.ALLOWED_PLUS.value: "autorisé PLUS",
    AccessLevel.BLOCKED.value: "bloqué",
    AccessLevel.TIME_LIMIT.value: "limite de temps",
    AccessLevel.GROUP.value: "groupe",
    AccessLevel.BONUS.value: "bonus",
    AccessLevel.UNKNOWN.value: "inconnu",
}
