"""Write tools. Registered only when SALFELD_READ_ONLY is not set (see server.build_server).

Every tool takes `confirm: bool = False`, builds a Plan and hands it to the WriteGate:
without confirm=true it only returns a preview and changes nothing.
Tools are added one by one, each after a reversible live test.
"""

from __future__ import annotations

from typing import Annotated

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from ..context import AppContext
from ..errors import ValidationError
from ..format import humanize
from ..safety.validation import (
    validate_domain,
    validate_extension,
    validate_until,
    validate_write_level,
)
from ..safety.write_gate import Plan
from ..services.actions import LEVEL_LABELS
from .common import JsonDict, safe_tool, write_annotations

DeviceArg = Annotated[
    str | None,
    Field(description="Device name or id. Optional when the account has a single device."),
]
ConfirmArg = Annotated[
    bool,
    Field(
        description="Must be true to apply the change. Without it, only a preview is returned "
        "and nothing is modified."
    ),
]


UntilArg = Annotated[
    str,
    Field(
        description="End time, local time of the configured timezone, ISO format, in steps of "
        "5 minutes (08:00, 08:05, 08:10...), in the future and at most 7 days ahead. "
        "Example: 2026-11-29T08:35"
    ),
]
_NO_RESTRICTION = {"state": "none", "until": None}


def _until_expectation(
    app: AppContext, state: str, until, warning: str, extra: dict | None = None
) -> tuple[dict, dict]:
    """What the portal should report once applied, and the preview details to show."""
    expected = {"state": state, "until": until.isoformat()}
    details = {
        "until_resolved": until.isoformat(),
        "timezone": str(app.settings.timezone),
        "in": humanize(int((until - app.now()).total_seconds())),
        "warning": warning,
        **(extra or {}),
    }
    return expected, details


def register(server: MCPServer, app: AppContext) -> None:
    @server.tool(annotations=write_annotations(idempotent=True))
    @safe_tool
    async def set_extension(
        minutes: Annotated[
            int,
            Field(
                description="Extension for today, in minutes: 0 to 480 in steps of 5. 0 removes it."
            ),
        ],
        device: DeviceArg = None,
        confirm: ConfirmArg = False,
    ) -> JsonDict:
        """Set today's extra time for the device (added on top of today's limits).

        The value REPLACES today's extension (it is never added to the previous one), in steps
        of 5 minutes, and is reset at the start of the next day. WRITE TOOL: call once without
        confirm to preview, then with confirm=true to apply.
        """
        wanted = validate_extension(minutes)
        target = await app.devices.resolve(device, fresh=True)
        current = await app.actions.get_extension(target)
        if wanted == 0:
            summary = f"Retirer la prolongation du jour ({current} min actuellement)"
        else:
            summary = f"Fixer la prolongation du jour à {wanted} min ({current} min actuellement)"
        plan = Plan(
            summary=summary,
            before=current,
            after=wanted,
            apply=lambda: app.actions.set_extension(target, wanted),
            read_state=lambda: app.actions.wait_for_extension(target, wanted),
            details={
                "unit": "minutes",
                "note": "La prolongation s'ajoute aux limites du jour et repart à zéro demain.",
            },
        )
        return await app.gate.run(
            tool="set_extension",
            device=target,
            args={"minutes": wanted},
            confirm=confirm,
            plan=plan,
        )

    @server.tool(annotations=write_annotations(idempotent=True))
    @safe_tool
    async def sync_device(device: DeviceArg = None, confirm: ConfirmArg = False) -> JsonDict:
        """Ask the child's device to synchronise with the portal now.

        Useful after a change, so the device applies it sooner. The device only syncs if it
        is online; the call waits up to ~15 s and says whether a newer sync was seen.
        WRITE TOOL: call once without confirm to preview, then with confirm=true.
        """
        target = await app.devices.resolve(device, fresh=True)
        before = await app.actions.get_last_sync(target)
        plan = Plan(
            summary="Demander à l'appareil de se synchroniser maintenant",
            before=before,
            after="une synchronisation plus récente que la précédente",
            apply=lambda: app.actions.sync_now(target),
            read_state=lambda: app.actions.wait_for_sync(target, before),
            details={"last_sync_before": before},
            matches=lambda actual, _expected: actual is not None and actual != before,
        )
        return await app.gate.run(
            tool="sync_device",
            device=target,
            args={},
            confirm=confirm,
            plan=plan,
        )

    @server.tool(annotations=write_annotations(idempotent=True))
    @safe_tool
    async def block_device_until(
        until: UntilArg,
        device: DeviceArg = None,
        allow_plus_apps: Annotated[
            bool, Field(description="Keep Allowed PLUS apps (phone, contacts...) usable.")
        ] = False,
        confirm: ConfirmArg = False,
    ) -> JsonDict:
        """Block the child's device until a given time (the child sees a block screen).

        Replaces any block or disable already in place. Lift it with cancel_block. WRITE TOOL:
        call once without confirm to preview (it shows the resolved absolute time), then with
        confirm=true to apply.
        """
        end = validate_until(until, app.now(), app.settings.timezone)
        target = await app.devices.resolve(device, fresh=True)
        before = await app.actions.get_restriction(target)
        expected, details = _until_expectation(
            app,
            "blocked",
            end,
            "L'enfant ne pourra plus utiliser l'appareil jusqu'à cette heure.",
            {"allow_plus_apps": allow_plus_apps},
        )
        plan = Plan(
            summary=f"Bloquer l'appareil jusqu'au {end.strftime('%d/%m/%Y à %H:%M')}",
            before=before,
            after=expected,
            apply=lambda: app.actions.block_until(target, end, allow_plus_apps),
            read_state=lambda: app.actions.wait_for_restriction(target, expected),
            details=details,
        )
        return await app.gate.run(
            tool="block_device_until",
            device=target,
            args={"until": end.isoformat(), "allow_plus_apps": allow_plus_apps},
            confirm=confirm,
            plan=plan,
        )

    @server.tool(annotations=write_annotations(idempotent=True))
    @safe_tool
    async def disable_monitoring_until(
        until: UntilArg,
        device: DeviceArg = None,
        confirm: ConfirmArg = False,
    ) -> JsonDict:
        """Switch Child Control off until a given time (no limits, no filtering, no tracking).

        Meant for holidays or special occasions; the device stays usable. Replaces any block or
        disable already in place. Lift it with cancel_block. WRITE TOOL: call once without
        confirm to preview, then with confirm=true.
        """
        end = validate_until(until, app.now(), app.settings.timezone)
        target = await app.devices.resolve(device, fresh=True)
        before = await app.actions.get_restriction(target)
        expected, details = _until_expectation(
            app,
            "disabled",
            end,
            "Child Control sera désactivé : plus aucune limite, aucun filtre ni suivi "
            "jusqu'à cette heure.",
        )
        plan = Plan(
            summary=f"Désactiver Child Control jusqu'au {end.strftime('%d/%m/%Y à %H:%M')}",
            before=before,
            after=expected,
            apply=lambda: app.actions.disable_until(target, end),
            read_state=lambda: app.actions.wait_for_restriction(target, expected),
            details=details,
        )
        return await app.gate.run(
            tool="disable_monitoring_until",
            device=target,
            args={"until": end.isoformat()},
            confirm=confirm,
            plan=plan,
        )

    @server.tool(annotations=write_annotations(idempotent=True))
    @safe_tool
    async def cancel_block(device: DeviceArg = None, confirm: ConfirmArg = False) -> JsonDict:
        """Lift a block or a "disabled until" that is currently in place.

        WRITE TOOL: call once without confirm to preview, then with confirm=true.
        """
        target = await app.devices.resolve(device, fresh=True)
        before = await app.actions.get_restriction(target)
        plan = Plan(
            summary="Annuler le blocage ou la désactivation en cours",
            before=before,
            after=_NO_RESTRICTION,
            apply=lambda: app.actions.cancel_until(target),
            read_state=lambda: app.actions.wait_for_restriction(target, _NO_RESTRICTION),
            details={"nothing_active_now": before["state"] == "none"},
        )
        return await app.gate.run(
            tool="cancel_block", device=target, args={}, confirm=confirm, plan=plan
        )

    @server.tool(annotations=write_annotations(idempotent=True))
    @safe_tool
    async def set_web_entry(
        domain: Annotated[
            str, Field(description="Bare host name, e.g. example.org (no https://, path or port).")
        ],
        access_level: Annotated[str, Field(description="One of: allowed, allowed_plus, blocked.")],
        device: DeviceArg = None,
        confirm: ConfirmArg = False,
    ) -> JsonDict:
        """Add a website to the web list, or change its access level.

        allowed: reachable (and exempt from category filters); allowed_plus: still reachable
        after the device limit has expired; blocked: cannot be opened. Time limits and groups
        are not settable here. WRITE TOOL: call once without confirm to preview, then with
        confirm=true to apply.
        """
        host = validate_domain(domain)
        level = validate_write_level(access_level)
        target = await app.devices.resolve(device, fresh=True)
        current = await app.actions.get_web_entry(target, host)
        before = app.actions.web_state(current)
        expected = {"exists": True, "access_level": level}
        warnings = []
        if current and current["access_level"] in ("time_limit", "group", "bonus", "unknown"):
            label = LEVEL_LABELS.get(current["access_level"], current["access_level"])
            warnings.append(
                f"L'entrée a actuellement le niveau « {label} » : il sera remplacé et sa limite "
                "ne s'appliquera plus (les valeurs de limite restent enregistrées)."
            )
        action = "Ajouter" if current is None else "Passer"
        plan = Plan(
            summary=f"{action} {host} en « {LEVEL_LABELS[level]} » dans la liste web",
            before=before,
            after=expected,
            apply=lambda: app.actions.set_web_entry(target, host, level, current),
            read_state=lambda: app.actions.wait_for_web_entry(target, host, expected),
            details={"domain": host, "new_entry": current is None, "warnings": warnings},
        )
        return await app.gate.run(
            tool="set_web_entry",
            device=target,
            args={"domain": host, "access_level": level},
            confirm=confirm,
            plan=plan,
        )

    @server.tool(annotations=write_annotations(idempotent=True))
    @safe_tool
    async def remove_web_entry(
        domain: Annotated[str, Field(description="Host name of the entry to remove.")],
        device: DeviceArg = None,
        confirm: ConfirmArg = False,
    ) -> JsonDict:
        """Remove a website from the web list (it then falls back to the category filters).

        Fails if the domain is not in the list. WRITE TOOL: call once without confirm to
        preview, then with confirm=true to apply.
        """
        host = validate_domain(domain)
        target = await app.devices.resolve(device, fresh=True)
        current = await app.actions.get_web_entry(target, host)
        if current is None:
            raise ValidationError(f"{host} n'est pas dans la liste web")
        expected = {"exists": False, "access_level": None}
        label = LEVEL_LABELS.get(current["access_level"], current["access_level"])
        plan = Plan(
            summary=f"Retirer {current['name']} de la liste web (niveau actuel : {label})",
            before=app.actions.web_state(current),
            after=expected,
            apply=lambda: app.actions.remove_web_entry(target, host, current),
            read_state=lambda: app.actions.wait_for_web_entry(target, host, expected),
            details={
                "domain": current["name"],
                "warning": "Le site n'aura plus de règle propre : seuls les filtres et la "
                "limite de l'appareil s'appliqueront.",
            },
        )
        return await app.gate.run(
            tool="remove_web_entry",
            device=target,
            args={"domain": host},
            confirm=confirm,
            plan=plan,
        )

    @server.tool(annotations=write_annotations(idempotent=True))
    @safe_tool
    async def set_app_access_level(
        app_name: Annotated[
            str, Field(description="App name as shown in list_apps (e.g. Chrome) or its package.")
        ],
        access_level: Annotated[str, Field(description="One of: allowed, allowed_plus, blocked.")],
        device: DeviceArg = None,
        confirm: ConfirmArg = False,
    ) -> JsonDict:
        """Allow, always-allow (Allowed PLUS) or block one app on the child's device.

        A blocked app cannot be started. Time limits and groups are not settable here, and Child
        Control itself cannot be changed. WRITE TOOL: call once without confirm to preview, then
        with confirm=true to apply.
        """
        level = validate_write_level(access_level)
        target = await app.devices.resolve(device, fresh=True)
        found = await app.actions.find_app(target, app_name)
        before = {"access_level": found["access_level"]}
        expected = {"access_level": level}
        warnings = []
        if found["access_level"] in ("time_limit", "group", "bonus", "unknown"):
            label = LEVEL_LABELS.get(found["access_level"], found["access_level"])
            warnings.append(
                f"L'application a actuellement le niveau « {label} » : il sera remplacé et sa "
                "limite ne s'appliquera plus (les valeurs de limite restent enregistrées)."
            )
        if level == "blocked":
            warnings.append("L'enfant ne pourra plus lancer cette application.")
        plan = Plan(
            summary=(
                f"Passer {found['name']} de « {LEVEL_LABELS.get(found['access_level'], '?')} » "
                f"à « {LEVEL_LABELS[level]} »"
            ),
            before=before,
            after=expected,
            apply=lambda: app.actions.set_app_access_level(target, found, level),
            read_state=lambda: app.actions.wait_for_app_level(target, found, expected),
            details={"app": found["name"], "package": found["package"], "warnings": warnings},
        )
        return await app.gate.run(
            tool="set_app_access_level",
            device=target,
            args={"app": found["package"], "access_level": level},
            confirm=confirm,
            plan=plan,
        )
