"""What the four tools do: find the plug, read it, plan a change, apply it, read it back."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from mcp_kit.logging_setup import register_secrets
from mcp_kit.write_gate import Plan

from . import endpoints
from .client import TapoClient
from .errors import DeviceOfflineError, DeviceSelectionError, ValidationError
from .models import CountdownRule, DeviceEntry, DeviceInfo

READBACK_ATTEMPTS = 3
READBACK_DELAY = 2.0
MAX_MINUTES = 1439  # the Tapo app allows up to 23 h 59 min
TIMER_TOLERANCE_MINUTES = 2  # the plug counts down in whole minutes at best

STATES = ("on", "off")


@dataclass(frozen=True)
class Plug:
    """The target of a write, as the write gate and the audit log show it (never the full id)."""

    device_id: str
    device_name: str


def mask_id(device_id: str) -> str:
    return f"…{device_id[-4:]}" if len(device_id) > 4 else "…"


def parse_state(value: str) -> bool:
    """`on` / `off` (any case) to a boolean."""
    if not isinstance(value, str) or value.strip().lower() not in STATES:
        raise ValidationError("state doit valoir « on » ou « off »")
    return value.strip().lower() == "on"


def parse_minutes(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError("minutes doit être un nombre entier")
    if not 0 <= value <= MAX_MINUTES:
        raise ValidationError(
            f"minutes doit être compris entre 1 et {MAX_MINUTES} (0 annule la minuterie), "
            f"reçu : {value}"
        )
    return value


def state_name(on: bool) -> str:
    return "on" if on else "off"


class TapoService:
    def __init__(
        self,
        client: TapoClient,
        configured_device: str | None,
        now: Callable[[], datetime],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._client = client
        self._configured = configured_device
        self._now = now
        self._sleep = sleep
        self._plug: DeviceEntry | None = None

    # --- finding the plug ------------------------------------------------------------------

    async def plug(self) -> DeviceEntry:
        """The plug to talk to: the configured one, else the only plug of the account."""
        if self._plug is not None:
            return self._plug
        entries = DeviceEntry.parse_list(await self._client.device_list())
        plugs = [e for e in entries if e.is_plug]
        if self._configured:
            wanted = self._configured.strip().lower()
            matches = [
                p for p in plugs if p.device_id.lower() == wanted or p.name.lower() == wanted
            ]
            if not matches:
                names = ", ".join(p.name or "sans nom" for p in plugs) or "aucune"
                raise DeviceSelectionError(
                    f"Aucune prise ne correspond à TAPO_DEVICE. Prises du compte : {names}"
                )
            chosen = matches[0]
        elif len(plugs) == 1:
            chosen = plugs[0]
        elif not plugs:
            raise DeviceSelectionError("Aucune prise Tapo trouvée sur ce compte")
        else:
            names = ", ".join(p.name or "sans nom" for p in plugs)
            raise DeviceSelectionError(
                f"Plusieurs prises sur ce compte : {names}. "
                "Renseignez TAPO_DEVICE avec le nom de celle à piloter."
            )
        # From now on the id is masked in every log line.
        register_secrets(chosen.device_id)
        self._plug = chosen
        return chosen

    async def target(self) -> Plug:
        chosen = await self.plug()
        return Plug(mask_id(chosen.device_id), chosen.name or "Prise Tapo")

    # --- reads -----------------------------------------------------------------------------

    async def _info(self) -> DeviceInfo:
        plug = await self.plug()
        result = await self._client.passthrough(
            plug.device_id, endpoints.GET_DEVICE_INFO, write=False
        )
        return DeviceInfo.parse(result)

    async def _rules(self) -> list[CountdownRule]:
        plug = await self.plug()
        result = await self._client.passthrough(
            plug.device_id, endpoints.GET_COUNTDOWN, write=False
        )
        return CountdownRule.parse_list(result)

    def _timer(self, rules: list[CountdownRule]) -> dict[str, Any] | None:
        """The next rule to fire, as the tools show it."""
        active = [r for r in rules if r.active]
        if not active:
            return None
        nxt = min(active, key=lambda r: r.remaining)
        minutes = max(1, round(nxt.remaining / 60))
        at = (self._now() + timedelta(seconds=nxt.remaining)).replace(microsecond=0)
        timer: dict[str, Any] = {
            "state": state_name(nxt.on),
            "remaining_minutes": minutes,
            "at": at.isoformat(),
        }
        if len(active) > 1:
            timer["rules"] = len(active)
        return timer

    async def status(self) -> dict[str, Any]:
        """Name, online, on, timer: two requests."""
        plug = await self.plug()
        base = {"name": plug.name}
        try:
            info = await self._info()
            rules = await self._rules()
        except DeviceOfflineError as exc:
            return {**base, "online": False, "on": None, "timer": None, "message": str(exc)}
        return {**base, "online": True, "on": info.on, "timer": self._timer(rules)}

    async def timer(self) -> dict[str, Any]:
        """Only the timer: one request."""
        plug = await self.plug()
        try:
            rules = await self._rules()
        except DeviceOfflineError as exc:
            return {"name": plug.name, "online": False, "timer": None, "message": str(exc)}
        return {"name": plug.name, "online": True, "timer": self._timer(rules)}

    # --- set_status ------------------------------------------------------------------------

    async def plan_status(self, on: bool) -> tuple[Plan | None, dict[str, Any]]:
        """Read the plug and build the plan. Returns (plan, current state); None = nothing to do."""
        plug = await self.plug()
        info = await self._info()  # raises DeviceOfflineError: nothing is sent to an offline plug
        before = {"on": info.on}
        if info.on == on:
            return None, before
        after = {"on": on}
        rules = await self._rules()
        details: dict[str, Any] = {}
        timer = self._timer(rules)
        if timer is not None:
            details["timer"] = (
                f"Une minuterie est en cours (passage à « {timer['state']} » dans "
                f"{timer['remaining_minutes']} min) : elle n'est pas modifiée."
            )
        return (
            Plan(
                summary=f"Mettre la prise « {plug.name} » sur « {state_name(on)} » "
                f"(actuellement : « {state_name(info.on)} »)",
                before=before,
                after=after,
                apply=lambda: self._apply_status(plug, on),
                read_state=lambda: self._wait_status(after),
                details=details,
            ),
            before,
        )

    async def _apply_status(self, plug: DeviceEntry, on: bool) -> None:
        await self._client.passthrough(
            plug.device_id, endpoints.SET_DEVICE_INFO, endpoints.power_params(on), write=True
        )

    async def _wait_status(self, expected: dict[str, Any]) -> dict[str, Any]:
        state: dict[str, Any] = {}
        for _ in range(READBACK_ATTEMPTS):
            await self._sleep(READBACK_DELAY)
            state = {"on": (await self._info()).on}
            if state == expected:
                break
        return state

    # --- set_timer -------------------------------------------------------------------------

    async def plan_timer(self, on: bool, minutes: int) -> tuple[Plan | None, dict[str, Any]]:
        """`minutes` > 0: in that time the plug goes to `on`. 0 cancels. None = nothing to do."""
        plug = await self.plug()
        info = await self._info()  # offline: nothing is sent
        rules = await self._rules()
        current = self._timer(rules)
        before = {"on": info.on, "timer": current}

        if minutes == 0:
            if not rules:
                return None, before
            after: dict[str, Any] = {"timer": None}
            summary = f"Annuler la minuterie de la prise « {plug.name} »"
            details: dict[str, Any] = {}
            apply = lambda: self._cancel_timer(plug, rules)  # noqa: E731
        else:
            at = (self._now() + timedelta(minutes=minutes)).replace(second=0, microsecond=0)
            after = {"timer": {"state": state_name(on), "minutes": minutes}}
            summary = (
                f"Dans {minutes} min, mettre la prise « {plug.name} » sur « {state_name(on)} »"
            )
            details = {"at": at.isoformat(), "note": "L'état actuel de la prise n'est pas modifié."}
            if current is not None:
                details["replaces"] = (
                    f"La minuterie en cours (passage à « {current['state']} » dans "
                    f"{current['remaining_minutes']} min) sera remplacée."
                )
            apply = lambda: self._set_timer(plug, rules, on, minutes)  # noqa: E731

        def matches(actual: Any, expected: Any) -> bool:
            got, want = (actual or {}).get("timer"), expected["timer"]
            if want is None:
                return got is None
            return (
                got is not None
                and got["state"] == want["state"]
                and abs(got["remaining_minutes"] - want["minutes"]) <= TIMER_TOLERANCE_MINUTES
            )

        return (
            Plan(
                summary=summary,
                before={"timer": current},
                after=after,
                apply=apply,
                read_state=lambda: self._wait_timer(after, matches),
                details=details,
                matches=matches,
            ),
            before,
        )

    async def _set_timer(
        self, plug: DeviceEntry, rules: list[CountdownRule], on: bool, minutes: int
    ) -> None:
        """One rule at a time: edit the existing one, or add the first."""
        send = self._client.passthrough
        if rules:
            first, *rest = rules
            await send(
                plug.device_id,
                endpoints.EDIT_COUNTDOWN,
                endpoints.countdown_edit_params(first.rule_id, minutes, on),
                write=True,
            )
            if rest:  # keep a single timer
                await send(
                    plug.device_id,
                    endpoints.REMOVE_COUNTDOWN,
                    endpoints.countdown_remove_params([r.rule_id for r in rest]),
                    write=True,
                )
        else:
            await send(
                plug.device_id,
                endpoints.ADD_COUNTDOWN,
                endpoints.countdown_params(minutes, on),
                write=True,
            )

    async def _cancel_timer(self, plug: DeviceEntry, rules: list[CountdownRule]) -> None:
        await self._client.passthrough(
            plug.device_id,
            endpoints.REMOVE_COUNTDOWN,
            endpoints.countdown_remove_params([r.rule_id for r in rules]),
            write=True,
        )

    async def _wait_timer(
        self, expected: dict[str, Any], matches: Callable[[Any, Any], bool]
    ) -> dict[str, Any]:
        state: dict[str, Any] = {}
        for _ in range(READBACK_ATTEMPTS):
            await self._sleep(READBACK_DELAY)
            state = {"timer": self._timer(await self._rules())}
            if matches(state, expected):
                break
        return state
