"""What the two tools do: read the heater, plan a change, apply it, read it back."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from mcp_kit.logging_setup import register_secrets
from mcp_kit.write_gate import Plan

from . import endpoints
from .client import AristonClient
from .errors import GatewayError, PartialWriteError, ValidationError
from .models import MANUAL, MainData, Plant, ShowersData, mode_name

# After a write the portal may still show the old value for a few seconds.
READBACK_ATTEMPTS = 3
READBACK_DELAY = 2.0

ENERGY_WARNING = (
    "Chauffer pour plus de douches consomme plus d'énergie : le chauffe-eau reste en mode "
    "manuel tant que personne ne le remet en mode programme."
)


@dataclass(frozen=True)
class Heater:
    """The target of a write, as the write gate and the audit log show it (never the full id)."""

    device_id: str
    device_name: str


def mask_gateway(gateway: str) -> str:
    return f"…{gateway[-4:]}" if len(gateway) > 4 else "…"


def state_of(main: MainData, showers: ShowersData) -> dict[str, Any]:
    return {"mode": mode_name(main.mode), "showers_requested": showers.requested}


class AristonService:
    def __init__(
        self,
        client: AristonClient,
        configured_gateway: str | None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._client = client
        self._gateway = configured_gateway
        self._sleep = sleep

    # --- gateway ---------------------------------------------------------------------------

    async def gateway(self) -> str:
        """The installation to talk to: configured, else the only one of the account."""
        if self._gateway:
            return self._gateway
        plants = Plant.parse_list(await self._client.get(endpoints.PLANTS))
        if not plants:
            raise GatewayError("Aucune installation Ariston trouvée sur ce compte")
        if len(plants) > 1:
            names = ", ".join(f"{p.name or 'sans nom'} ({mask_gateway(p.gateway)})" for p in plants)
            raise GatewayError(
                f"Plusieurs installations sur ce compte : {names}. "
                "Renseignez ARISTON_GATEWAY_ID avec l'identifiant de celle à piloter."
            )
        self._gateway = plants[0].gateway
        register_secrets(self._gateway)  # so it is masked in every log line from now on
        return self._gateway

    async def heater(self) -> Heater:
        return Heater(mask_gateway(await self.gateway()), "Chauffe-eau Ariston Velis")

    # --- reads -----------------------------------------------------------------------------

    async def main_data(self) -> MainData:
        return MainData.parse(await self._client.get(endpoints.main_data(await self.gateway())))

    async def showers_data(self) -> ShowersData:
        return ShowersData.parse(await self._client.get(endpoints.plant_data(await self.gateway())))

    async def status(self) -> dict[str, Any]:
        """One request: mode, heating, showers ready."""
        main = await self.main_data()
        return {
            "mode": {"name": mode_name(main.mode), "code": main.mode},
            "heating": main.heating,
            "showers_ready": main.showers_ready,
        }

    async def read_state(self) -> dict[str, Any]:
        return state_of(await self.main_data(), await self.showers_data())

    # --- set_manual_mode -------------------------------------------------------------------

    async def plan_manual_mode(self, showers: int) -> tuple[Plan | None, dict[str, Any]]:
        """Validate, read the current state and build the plan.

        Returns (plan, state): the plan is None when there is nothing to change.
        """
        if isinstance(showers, bool) or not isinstance(showers, int):
            raise ValidationError("showers doit être un nombre entier de douches")
        main = await self.main_data()
        current = await self.showers_data()
        if not 1 <= showers <= current.maximum:
            raise ValidationError(
                f"showers doit être compris entre 1 et {current.maximum} (reçu : {showers})"
            )
        before = state_of(main, current)
        after = {"mode": "MANUAL", "showers_requested": showers}
        if before == after:
            return None, before

        write_mode = main.mode != MANUAL
        write_showers = current.requested != showers
        plan = Plan(
            summary=f"Passer en mode manuel pour {showers} douche(s) "
            f"(actuellement : {before['mode']}, {current.requested} douche(s) demandée(s))",
            before=before,
            after=after,
            apply=lambda: self._apply(
                main.mode, current.requested, showers, write_mode, write_showers
            ),
            read_state=lambda: self._wait_for(after),
            details={"warning": ENERGY_WARNING},
        )
        return plan, before

    async def _apply(
        self, old_mode: int, old_showers: int, showers: int, write_mode: bool, write_showers: bool
    ) -> None:
        gateway = await self.gateway()
        if write_mode:
            await self._client.post(
                endpoints.mode_path(gateway), endpoints.change_body(old_mode, MANUAL)
            )
        if write_showers:
            try:
                await self._client.post(
                    endpoints.showers_path(gateway), endpoints.change_body(old_showers, showers)
                )
            except Exception as exc:
                if not write_mode:
                    raise
                raise PartialWriteError(await self._partial_message(exc)) from None

    async def _partial_message(self, cause: Exception) -> str:
        try:
            state = await self.read_state()
            now = (
                f"état relu : mode {state['mode']}, "
                f"{state['showers_requested']} douche(s) demandée(s)"
            )
        except Exception:  # noqa: BLE001 - the original failure matters more
            now = "état actuel illisible"
        return (
            "Le mode manuel a été appliqué, mais le réglage du nombre de douches a échoué "
            f"({type(cause).__name__}) ; {now}. Relancer l'appel pour terminer."
        )

    async def _wait_for(self, expected: dict[str, Any]) -> dict[str, Any]:
        """Read back until the portal shows the expected state, a few times at most."""
        state: dict[str, Any] = {}
        for _ in range(READBACK_ATTEMPTS):
            await self._sleep(READBACK_DELAY)
            state = await self.read_state()
            if state == expected:
                break
        return state
