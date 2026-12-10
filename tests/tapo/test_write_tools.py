import json

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from tapo_mcp import endpoints
from tapo_mcp.server import build_server
from tapo_mcp.service import MAX_MINUTES, READBACK_ATTEMPTS, READBACK_DELAY

from .fakes import DEVICE_ID, MAC, PASSWORD, TOKEN, USER


async def call(server, name, **args):
    result = await server.call_tool(name, args)
    return json.loads(result.content[0].text)


def audit(settings):
    path = settings.audit_log
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def timer_rule(remain=900, on=False, rule_id="rule1"):
    return {
        "id": rule_id,
        "enable": True,
        "delay": remain,
        "desired_states": {"on": on},
        "remain": remain,
    }


# --- the tools ---------------------------------------------------------------------------------


async def test_four_tools_with_the_right_hints(server):
    tools = {t.name: t for t in await server.list_tools()}
    assert set(tools) == {"get_status", "get_timer", "set_status", "set_timer"}
    for name in ("set_status", "set_timer"):
        hints = tools[name].annotations
        assert (hints.read_only_hint, hints.destructive_hint, hints.idempotent_hint) == (
            False,
            False,
            True,
        )
    assert set(tools["set_status"].input_schema["properties"]) == {"state", "confirm"}
    assert set(tools["set_timer"].input_schema["properties"]) == {"state", "minutes", "confirm"}
    assert tools["set_timer"].input_schema["required"] == ["state", "minutes"]


async def test_read_only_setting_removes_the_write_tools(settings, make_app):
    from dataclasses import replace

    app, s = make_app(replace(settings, read_only=True))
    server = build_server(s, app)
    assert sorted(t.name for t in await server.list_tools()) == ["get_status", "get_timer"]
    with pytest.raises(Exception, match="set_status"):
        await server.call_tool("set_status", {"state": "on", "confirm": True})


# --- set_status --------------------------------------------------------------------------------


async def test_without_confirm_nothing_is_written_or_audited(server, cloud, settings):
    out = await call(server, "set_status", state="on")
    assert out["status"] == "preview" and out["confirmation_required"] is True
    assert out["before"] == {"on": False} and out["after"] == {"on": True}
    assert cloud.writes() == [] and cloud.on is False and audit(settings) == []


async def test_confirmed_write_turns_the_plug_on_with_one_command(server, cloud, settings):
    out = await call(server, "set_status", state="on", confirm=True)
    assert cloud.writes() == [endpoints.SET_DEVICE_INFO] and cloud.on is True
    assert out["status"] == "applied" and out["pending_sync"] is False
    assert out["before"] == {"on": False} and out["after"] == {"on": True}
    [row] = audit(settings)
    assert row["tool"] == "set_status" and row["args"] == {"state": "on"} and row["result"] == "ok"


async def test_the_command_sent_is_device_on(server, cloud):
    await call(server, "set_status", state="on", confirm=True)
    sent = [json.loads(b["requestData"]) for *_, b in cloud.calls if "requestData" in b]
    assert {"method": endpoints.SET_DEVICE_INFO, "params": {"device_on": True}} in sent


@pytest.mark.parametrize("word", ["ON", " On ", "on"])
async def test_the_state_is_read_in_any_case(server, cloud, word):
    assert (await call(server, "set_status", state=word, confirm=True))["status"] == "applied"


@pytest.mark.parametrize("bad", ["dim", "", "1", "true", "toggle"])
async def test_any_other_state_is_refused_before_any_call(server, cloud, bad):
    with pytest.raises(ToolError, match="on.*off"):
        await call(server, "set_status", state=bad, confirm=True)
    assert cloud.calls == []


@pytest.mark.parametrize("confirm", [False, True])
async def test_already_in_that_state_nothing_is_written(server, cloud, settings, confirm):
    cloud.on = True
    out = await call(server, "set_status", state="on", confirm=confirm)
    assert out["status"] == "unchanged" and "rien à modifier" in out["message"]
    assert cloud.writes() == [] and audit(settings) == []


async def test_an_offline_plug_gets_nothing(server, cloud, settings):
    cloud.online = False
    with pytest.raises(ToolError, match="hors ligne"):
        await call(server, "set_status", state="on", confirm=True)
    assert cloud.writes() == [] and audit(settings) == []


async def test_the_preview_mentions_a_timer_that_is_left_alone(server, cloud):
    cloud.rules = [timer_rule(remain=1500, on=False)]
    out = await call(server, "set_status", state="on")
    assert "n'est pas modifiée" in out["details"]["timer"] and "25 min" in out["details"]["timer"]


async def test_set_status_leaves_the_timer_alone(server, cloud):
    cloud.rules = [timer_rule(remain=1500, on=False)]
    await call(server, "set_status", state="on", confirm=True)
    assert cloud.rules == [timer_rule(remain=1500, on=False)]
    assert cloud.writes() == [endpoints.SET_DEVICE_INFO]


async def test_values_that_show_up_late_are_waited_for(server, cloud, sleeps):
    cloud.on = False
    original = cloud._run
    reads = {"n": 0}

    def lagging(method, params):
        if method == endpoints.GET_DEVICE_INFO and cloud.on:
            reads["n"] += 1
            if reads["n"] == 1:
                out = original(method, params)
                out["result"]["device_on"] = False  # the first read-back still shows the old value
                return out
        return original(method, params)

    cloud._run = lagging
    out = await call(server, "set_status", state="on", confirm=True)
    assert out["pending_sync"] is False and out["after"] == {"on": True}
    assert sleeps.count(READBACK_DELAY) == 2


async def test_a_state_that_never_shows_is_pending_after_a_bounded_wait(server, cloud, sleeps):
    cloud.apply_effect = False
    out = await call(server, "set_status", state="on", confirm=True)
    assert out["status"] == "applied" and out["pending_sync"] is True
    assert sleeps.count(READBACK_DELAY) == READBACK_ATTEMPTS and cloud.writes() == [
        endpoints.SET_DEVICE_INFO
    ]


async def test_a_refusal_of_the_plug_is_an_error_and_is_audited(server, cloud, settings):
    cloud.device_error[endpoints.SET_DEVICE_INFO] = -1008
    with pytest.raises(ToolError, match="-1008"):
        await call(server, "set_status", state="on", confirm=True)
    assert audit(settings)[0]["result"] == "error" and cloud.on is False


async def test_the_audit_and_the_outputs_hold_no_secret_or_full_id(server, cloud, settings):
    outputs = [
        json.dumps(await call(server, "set_status", state="on", confirm=confirm))
        for confirm in (False, True)
    ]
    raw = settings.audit_log.read_text() + "".join(outputs)
    for secret in (DEVICE_ID, MAC, USER, PASSWORD, TOKEN):
        assert secret not in raw
    assert DEVICE_ID[-4:] in raw  # the masked id


# --- set_timer ---------------------------------------------------------------------------------


async def test_preview_of_a_timer_changes_nothing(server, cloud, settings):
    out = await call(server, "set_timer", state="off", minutes=30)
    assert out["status"] == "preview"
    assert out["after"] == {"timer": {"state": "off", "minutes": 30}} and out["before"] == {
        "timer": None
    }
    assert out["details"]["at"] == "2026-12-09T20:30:00+01:00"
    assert "pas modifié" in out["details"]["note"]
    assert cloud.writes() == [] and cloud.rules == [] and audit(settings) == []


async def test_a_new_timer_is_one_add_command_with_the_delay_in_seconds(server, cloud, settings):
    cloud.on = True
    out = await call(server, "set_timer", state="off", minutes=30, confirm=True)
    assert cloud.writes() == [endpoints.ADD_COUNTDOWN]
    [stored] = cloud.rules
    assert stored["delay"] == 1800 and stored["desired_states"] == {"on": False}
    assert stored["enable"] is True
    assert out["status"] == "applied" and out["pending_sync"] is False
    assert (
        out["after"]["timer"]["state"] == "off" and out["after"]["timer"]["remaining_minutes"] == 30
    )
    assert cloud.on is True  # the present state of the plug is not touched
    [row] = audit(settings)
    assert row["tool"] == "set_timer" and row["args"] == {"state": "off", "minutes": 30}


async def test_a_timer_to_switch_on(server, cloud):
    out = await call(server, "set_timer", state="on", minutes=90, confirm=True)
    assert cloud.rules[0]["desired_states"] == {"on": True} and cloud.rules[0]["delay"] == 5400
    assert out["after"]["timer"]["state"] == "on"


async def test_a_new_timer_replaces_the_old_one_instead_of_adding(server, cloud):
    cloud.rules = [timer_rule(remain=900, on=False)]
    out = await call(server, "set_timer", state="on", minutes=45, confirm=True)
    assert cloud.writes() == [endpoints.EDIT_COUNTDOWN]
    assert len(cloud.rules) == 1 and cloud.rules[0]["desired_states"] == {"on": True}
    assert cloud.rules[0]["delay"] == 2700
    assert out["before"]["timer"]["state"] == "off"


async def test_the_preview_says_which_timer_would_be_replaced(server, cloud):
    cloud.rules = [timer_rule(remain=900, on=False)]
    out = await call(server, "set_timer", state="on", minutes=45)
    assert "sera remplacée" in out["details"]["replaces"] and "15 min" in out["details"]["replaces"]


async def test_extra_rules_are_removed_to_keep_a_single_timer(server, cloud):
    cloud.max_rules = 3
    cloud.rules = [timer_rule(900, rule_id="a"), timer_rule(1200, rule_id="b")]
    await call(server, "set_timer", state="off", minutes=10, confirm=True)
    assert cloud.writes() == [endpoints.EDIT_COUNTDOWN, endpoints.REMOVE_COUNTDOWN]
    assert [r["id"] for r in cloud.rules] == ["a"]


async def test_zero_cancels_the_timer(server, cloud, settings):
    cloud.rules = [timer_rule(remain=900)]
    preview = await call(server, "set_timer", state="off", minutes=0)
    assert preview["status"] == "preview" and "Annuler" in preview["change"]
    assert cloud.rules != [] and audit(settings) == []
    out = await call(server, "set_timer", state="off", minutes=0, confirm=True)
    assert cloud.rules == [] and cloud.writes() == [endpoints.REMOVE_COUNTDOWN]
    assert out["after"] == {"timer": None} and out["pending_sync"] is False


@pytest.mark.parametrize("confirm", [False, True])
async def test_cancelling_when_there_is_no_timer_writes_nothing(server, cloud, settings, confirm):
    out = await call(server, "set_timer", state="off", minutes=0, confirm=confirm)
    assert out["status"] == "unchanged" and "Aucune minuterie" in out["message"]
    assert cloud.writes() == [] and audit(settings) == []


@pytest.mark.parametrize("bad", [-1, MAX_MINUTES + 1, 1440, 100000])
async def test_minutes_outside_the_range_are_refused_with_the_range(server, cloud, bad):
    with pytest.raises(ToolError, match=f"entre 1 et {MAX_MINUTES}"):
        await call(server, "set_timer", state="off", minutes=bad, confirm=True)
    assert cloud.calls == []


@pytest.mark.parametrize("bad", ["soon", 2.5, None])
async def test_minutes_that_are_not_an_integer_are_refused(server, cloud, bad):
    with pytest.raises(Exception):  # noqa: B017 - pydantic or our own check, both refuse
        await call(server, "set_timer", state="off", minutes=bad, confirm=True)
    assert cloud.writes() == []


async def test_the_longest_timer_is_accepted(server, cloud):
    out = await call(server, "set_timer", state="off", minutes=MAX_MINUTES, confirm=True)
    assert out["status"] == "applied" and cloud.rules[0]["delay"] == MAX_MINUTES * 60


async def test_a_bad_state_is_refused_before_any_call(server, cloud):
    with pytest.raises(ToolError, match="on.*off"):
        await call(server, "set_timer", state="dim", minutes=5, confirm=True)
    assert cloud.calls == []


async def test_an_offline_plug_gets_no_timer(server, cloud, settings):
    cloud.online = False
    with pytest.raises(ToolError, match="hors ligne"):
        await call(server, "set_timer", state="off", minutes=5, confirm=True)
    assert cloud.writes() == [] and audit(settings) == []


async def test_a_timer_that_never_shows_is_pending(server, cloud, sleeps):
    cloud.apply_effect = False
    out = await call(server, "set_timer", state="off", minutes=20, confirm=True)
    assert out["pending_sync"] is True and sleeps.count(READBACK_DELAY) == READBACK_ATTEMPTS


async def test_a_plug_that_refuses_timers_says_so_and_no_fallback_is_used(server, cloud, settings):
    cloud.device_error[endpoints.ADD_COUNTDOWN] = -1001
    with pytest.raises(ToolError, match=endpoints.ADD_COUNTDOWN):
        await call(server, "set_timer", state="off", minutes=20, confirm=True)
    assert cloud.rules == [] and audit(settings)[0]["result"] == "error"


async def test_a_cloud_that_does_not_relay_timers_says_so(server, cloud):
    cloud.cloud_error[endpoints.GET_COUNTDOWN] = -20104
    with pytest.raises(ToolError, match=endpoints.GET_COUNTDOWN):
        await call(server, "set_timer", state="off", minutes=20, confirm=True)
    assert cloud.writes() == []
