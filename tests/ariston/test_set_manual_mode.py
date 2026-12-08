import json

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from ariston_mcp.server import build_server
from ariston_mcp.service import READBACK_ATTEMPTS, READBACK_DELAY

from .fakes import GATEWAY, PASSWORD, TOKEN, USER

MODE = f"velis/medPlantData/{GATEWAY}/mode"
SHOWERS = f"velis/plantData/{GATEWAY}/showers"


async def call(server, **args):
    result = await server.call_tool("set_manual_mode", args)
    return json.loads(result.content[0].text)


def audit(settings):
    path = settings.audit_log
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


# --- the tool itself ------------------------------------------------------------------------


async def test_the_tool_is_a_write_tool_with_the_right_hints(server):
    tools = {t.name: t for t in await server.list_tools()}
    assert set(tools) == {"get_status", "set_manual_mode"}
    hints = tools["set_manual_mode"].annotations
    assert (hints.read_only_hint, hints.destructive_hint, hints.idempotent_hint) == (
        False,
        False,
        True,
    )
    assert set(tools["set_manual_mode"].input_schema["properties"]) == {"showers", "confirm"}
    assert tools["set_manual_mode"].input_schema["required"] == ["showers"]


async def test_read_only_setting_removes_the_write_tool(settings, make_app):
    app, s = make_app(settings, read_only=True)
    server = build_server(s, app)
    assert [t.name for t in await server.list_tools()] == ["get_status"]
    with pytest.raises(Exception, match="set_manual_mode"):
        await server.call_tool("set_manual_mode", {"showers": 2, "confirm": True})


# --- preview --------------------------------------------------------------------------------


async def test_without_confirm_nothing_is_written_or_audited(server, portal, settings):
    out = await call(server, showers=3)
    assert out["status"] == "preview" and out["confirmation_required"] is True
    assert out["before"] == {"mode": "PROGRAM", "showers_requested": 1}
    assert out["after"] == {"mode": "MANUAL", "showers_requested": 3}
    assert "énergie" in out["details"]["warning"]
    assert portal.writes() == [] and portal.mode == 5 and portal.requested == 1
    assert audit(settings) == []


async def test_confirm_false_is_a_preview_too(server, portal):
    assert (await call(server, showers=2, confirm=False))["status"] == "preview"
    assert portal.writes() == []


# --- validation -----------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [0, -1, 5, 100])
async def test_a_value_outside_the_range_is_refused_with_the_allowed_range(server, portal, bad):
    with pytest.raises(ToolError, match="entre 1 et 4"):
        await call(server, showers=bad, confirm=True)
    assert portal.writes() == []


@pytest.mark.parametrize("bad", ["two", 2.5, None])
async def test_a_non_integer_is_refused_before_any_call(server, portal, bad):
    with pytest.raises(Exception):  # noqa: B017 - pydantic or our own validation, both refuse
        await call(server, showers=bad, confirm=True)
    assert portal.writes() == []


async def test_the_maximum_comes_from_the_portal(server, portal):
    portal.maximum = 2
    with pytest.raises(ToolError, match="entre 1 et 2"):
        await call(server, showers=3)
    assert (await call(server, showers=2))["status"] == "preview"


async def test_a_missing_maximum_is_named(server, portal):
    portal.maximum = None
    with pytest.raises(ToolError, match="maxReqShw"):
        await call(server, showers=2)


# --- applying -------------------------------------------------------------------------------


async def test_confirmed_write_sets_the_mode_then_the_showers_with_old_and_new(server, portal):
    out = await call(server, showers=3, confirm=True)
    assert [(c[1], c[2]) for c in portal.writes()] == [
        (MODE, {"old": 5, "new": 1}),
        (SHOWERS, {"old": 1, "new": 3}),
    ]
    assert out["status"] == "applied" and out["pending_sync"] is False
    assert out["before"] == {"mode": "PROGRAM", "showers_requested": 1}
    assert out["after"] == {"mode": "MANUAL", "showers_requested": 3}
    assert (portal.mode, portal.requested) == (1, 3)


async def test_already_manual_only_the_showers_are_written(server, portal):
    portal.mode = 1
    await call(server, showers=2, confirm=True)
    assert [c[1] for c in portal.writes()] == [SHOWERS]


async def test_same_showers_only_the_mode_is_written(server, portal):
    portal.requested = 3
    await call(server, showers=3, confirm=True)
    assert [(c[1], c[2]) for c in portal.writes()] == [(MODE, {"old": 5, "new": 1})]


@pytest.mark.parametrize("confirm", [False, True])
async def test_already_in_that_state_nothing_is_written_and_it_says_so(
    server, portal, settings, confirm
):
    portal.mode, portal.requested = 1, 2
    out = await call(server, showers=2, confirm=confirm)
    assert out["status"] == "unchanged" and "rien à modifier" in out["message"]
    assert portal.writes() == [] and audit(settings) == []


async def test_it_never_touches_anything_but_mode_and_showers(server, portal):
    await call(server, showers=4, confirm=True)
    assert {c[1] for c in portal.writes()} == {MODE, SHOWERS}


# --- read-back ------------------------------------------------------------------------------


async def test_waits_for_values_that_show_up_late(server, portal, sleeps):
    portal.apply_after_reads = 1
    out = await call(server, showers=3, confirm=True)
    assert out["pending_sync"] is False and out["after"]["showers_requested"] == 3
    assert sleeps.count(READBACK_DELAY) == 2
    assert len(portal.writes()) == 2  # waiting only reads, it never writes again


async def test_a_value_that_never_shows_is_pending_after_a_bounded_wait(server, portal, sleeps):
    portal.apply_effect = False
    out = await call(server, showers=3, confirm=True)
    assert out["status"] == "applied" and out["pending_sync"] is True
    assert "prochaine synchronisation" in out["message"]
    assert out["expected"] == {"mode": "MANUAL", "showers_requested": 3}
    assert sleeps.count(READBACK_DELAY) == READBACK_ATTEMPTS
    assert len(portal.writes()) == 2


async def test_an_unreadable_read_back_does_not_hide_the_write(server, portal):
    import httpx

    original = portal._get

    def read_fails_once_written(path):
        if portal.writes() and path.startswith("velis/plantData"):
            return httpx.Response(500)
        return original(path)

    portal._get = read_fails_once_written
    out = await call(server, showers=3, confirm=True)
    assert out["status"] == "applied" and out["pending_sync"] is True and out["after"] is None


# --- failures -------------------------------------------------------------------------------


async def test_a_failure_of_the_second_write_says_what_is_already_applied(server, portal, settings):
    portal.fail[SHOWERS] = [500]
    with pytest.raises(ToolError) as exc:
        await call(server, showers=3, confirm=True)
    message = str(exc.value)
    assert "mode manuel a été appliqué" in message and "douches a échoué" in message
    assert "mode MANUAL" in message and "1 douche(s) demandée(s)" in message
    assert [c[1] for c in portal.writes()] == [MODE, SHOWERS]  # no automatic replay
    [row] = audit(settings)
    assert row["result"] == "error" and "mode manuel a été appliqué" in row["error"]


async def test_a_failure_of_the_first_write_stops_before_the_second(server, portal, settings):
    portal.fail[MODE] = [500]
    with pytest.raises(ToolError, match="indisponible"):
        await call(server, showers=3, confirm=True)
    assert [c[1] for c in portal.writes()] == [MODE]
    assert (portal.mode, portal.requested) == (5, 1)
    assert audit(settings)[0]["result"] == "error"


async def test_a_lone_failing_showers_write_is_a_plain_error(server, portal):
    portal.mode = 1
    portal.fail[SHOWERS] = [500]
    with pytest.raises(ToolError) as exc:
        await call(server, showers=3, confirm=True)
    assert "a été appliqué" not in str(exc.value)  # nothing was applied before it


# --- audit and secrets ----------------------------------------------------------------------


async def test_every_write_is_audited_without_secrets(server, portal, settings):
    await call(server, showers=3, confirm=True)
    [row] = audit(settings)
    assert row["tool"] == "set_manual_mode" and row["args"] == {"showers": 3}
    assert row["before"] == {"mode": "PROGRAM", "showers_requested": 1}
    assert row["after"] == {"mode": "MANUAL", "showers_requested": 3}
    assert row["result"] == "ok" and row["pending_sync"] is False
    raw = settings.audit_log.read_text()
    for secret in (USER, PASSWORD, TOKEN, GATEWAY):
        assert secret not in raw
    assert (settings.audit_log.stat().st_mode & 0o777) == 0o600


async def test_the_output_never_shows_the_full_gateway(server, portal):
    for confirm in (False, True):
        out = json.dumps(await call(server, showers=3, confirm=confirm), ensure_ascii=False)
        for secret in (USER, PASSWORD, TOKEN, GATEWAY):
            assert secret not in out
    assert "…" in out


async def test_a_second_identical_confirmed_call_is_unchanged(server, portal):
    await call(server, showers=3, confirm=True)
    portal.calls.clear()
    out = await call(server, showers=3, confirm=True)
    assert out["status"] == "unchanged" and portal.writes() == []
