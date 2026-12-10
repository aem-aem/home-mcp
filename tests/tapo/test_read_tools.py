import json

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from tapo_mcp import endpoints
from tapo_mcp.errors import DeviceSelectionError, UnexpectedResponseError
from tapo_mcp.models import decode_name

from .conftest import make_settings
from .fakes import DEVICE_ID, MAC, NAME, PASSWORD, TOKEN, USER, b64


async def call(server, name, **args):
    result = await server.call_tool(name, args)
    return json.loads(result.content[0].text)


def rule(remain=1500, on=False, enable=True, rule_id="rule1"):
    return {
        "id": rule_id,
        "enable": enable,
        "delay": 1800,
        "desired_states": {"on": on},
        "remain": remain,
    }


# --- get_status --------------------------------------------------------------------------------


async def test_status_of_a_plug_that_is_on_without_a_timer(server, cloud):
    cloud.on = True
    assert await call(server, "get_status") == {
        "name": NAME,
        "online": True,
        "on": True,
        "timer": None,
    }


async def test_status_with_a_timer_in_progress(server, cloud):
    cloud.rules = [rule(remain=1500, on=False)]
    out = await call(server, "get_status")
    assert out["timer"] == {
        "state": "off",
        "remaining_minutes": 25,
        "at": "2026-12-09T20:25:00+01:00",
    }


async def test_a_finished_or_disabled_rule_is_not_a_timer(server, cloud):
    cloud.rules = [rule(remain=0), rule(remain=600, enable=False, rule_id="rule2")]
    assert (await call(server, "get_status"))["timer"] is None


async def test_status_of_an_offline_plug_does_not_fail(server, cloud):
    cloud.online = False
    out = await call(server, "get_status")
    assert out["online"] is False and out["on"] is None and out["timer"] is None
    assert "hors ligne" in out["message"] and out["name"] == NAME


async def test_status_never_shows_ids_addresses_or_secrets(server, cloud):
    text = json.dumps(await call(server, "get_status"))
    for secret in (DEVICE_ID, MAC, "192.168.1.50", b64("MyWifi"), "MyWifi", USER, PASSWORD, TOKEN):
        assert secret not in text
    assert "4800" not in text  # the position of the plug


async def test_status_takes_two_requests_once_the_plug_is_known(server, cloud):
    await call(server, "get_status")
    cloud.calls.clear()
    await call(server, "get_status")
    assert [
        b.get("requestData") and json.loads(b["requestData"])["method"] for *_, b in cloud.calls
    ] == [
        endpoints.GET_DEVICE_INFO,
        endpoints.GET_COUNTDOWN,
    ]


@pytest.mark.parametrize("missing", ["device_on"])
async def test_a_missing_field_is_named(server, cloud, missing):
    original = cloud._run

    def without(method, params):
        out = original(method, params)
        if method == endpoints.GET_DEVICE_INFO:
            out["result"].pop(missing)
        return out

    cloud._run = without
    with pytest.raises(ToolError) as exc:
        await server.call_tool("get_status", {})
    assert missing in str(exc.value) and endpoints.GET_DEVICE_INFO in str(exc.value)


async def test_a_wrongly_typed_field_is_refused(server, cloud):
    original = cloud._run
    cloud._run = lambda m, p: (
        {"error_code": 0, "result": {"device_on": "yes"}}
        if m == endpoints.GET_DEVICE_INFO
        else original(m, p)
    )
    with pytest.raises(ToolError, match="device_on"):
        await server.call_tool("get_status", {})


async def test_the_read_tools_are_read_only(server):
    tools = {t.name: t for t in await server.list_tools()}
    for name in ("get_status", "get_timer"):
        assert tools[name].annotations.read_only_hint is True


# --- get_timer ---------------------------------------------------------------------------------


async def test_get_timer_without_a_timer(server, cloud):
    assert await call(server, "get_timer") == {"name": NAME, "online": True, "timer": None}


async def test_get_timer_reads_only_the_timer(server, cloud):
    cloud.rules = [rule(remain=3600, on=True)]
    await call(server, "get_timer")  # the plug is looked up and the session opened
    cloud.calls.clear()
    out = await call(server, "get_timer")
    assert out["timer"]["state"] == "on" and out["timer"]["remaining_minutes"] == 60
    assert out["timer"]["at"] == "2026-12-09T21:00:00+01:00"
    methods = [json.loads(b["requestData"])["method"] for *_, b in cloud.calls]
    assert methods == [endpoints.GET_COUNTDOWN]  # one request, and the on/off state is not read


async def test_get_timer_gives_the_next_rule_and_counts_them(server, cloud):
    cloud.rules = [rule(remain=7200), rule(remain=600, on=True, rule_id="rule2")]
    timer = (await call(server, "get_timer"))["timer"]
    assert timer["state"] == "on" and timer["remaining_minutes"] == 10 and timer["rules"] == 2


async def test_get_timer_of_an_offline_plug(server, cloud):
    cloud.online = False
    out = await call(server, "get_timer")
    assert out["online"] is False and out["timer"] is None and "hors ligne" in out["message"]


# --- finding the plug --------------------------------------------------------------------------


async def test_the_only_plug_is_discovered_once(app, cloud):
    plug = await app.service.plug()
    await app.service.plug()
    assert plug.name == NAME and plug.model == "P100"
    assert sum(1 for _, p, b in cloud.calls if p == "/" and b.get("method") == "getDeviceList") == 1


async def test_the_name_comes_decoded_from_base64(app):
    assert (await app.service.plug()).name == NAME


@pytest.mark.parametrize(
    "raw,expected", [("Prise", "Prise"), ("not base64!", "not base64!"), ("", "")]
)
def test_a_plain_name_is_kept_as_it_is(raw, expected):
    assert decode_name(raw) == expected


async def test_a_configured_name_or_id_picks_the_plug(tmp_path, make_app, cloud):
    other = {**cloud.plug_entry(), "deviceId": "OTHER", "alias": b64("Cave")}
    cloud.devices = [other, cloud.plug_entry()]
    for wanted in (NAME, NAME.upper(), DEVICE_ID):
        app, _ = make_app(make_settings(tmp_path, TAPO_DEVICE=wanted))
        assert (await app.service.plug()).device_id == DEVICE_ID


async def test_a_configured_device_that_matches_nothing_lists_the_names(tmp_path, make_app, cloud):
    app, _ = make_app(make_settings(tmp_path, TAPO_DEVICE="Garage"))
    with pytest.raises(DeviceSelectionError) as exc:
        await app.service.plug()
    assert NAME in str(exc.value) and DEVICE_ID not in str(exc.value)


async def test_several_plugs_without_a_choice_list_names_only(app, cloud):
    cloud.devices = [
        cloud.plug_entry(),
        {**cloud.plug_entry(), "deviceId": "OTHER2", "alias": b64("Cave")},
    ]
    with pytest.raises(DeviceSelectionError) as exc:
        await app.service.plug()
    message = str(exc.value)
    assert NAME in message and "Cave" in message and "TAPO_DEVICE" in message
    assert DEVICE_ID not in message and "OTHER2" not in message


async def test_no_plug_at_all_is_an_error(app, cloud):
    cloud.devices = [{**cloud.plug_entry(), "deviceType": "SMART.TAPOBULB"}]
    with pytest.raises(DeviceSelectionError, match="Aucune prise"):
        await app.service.plug()


async def test_a_device_list_without_the_list_is_an_unexpected_response(app, cloud):
    cloud.devices = None
    original = cloud.handle

    import httpx

    def broken(request):
        if request.url.path == "/" and b"getDeviceList" in request.content:
            return httpx.Response(200, json={"error_code": 0, "result": {}})
        return original(request)

    app.client._http._transport = httpx.MockTransport(broken)
    with pytest.raises(UnexpectedResponseError, match="deviceList"):
        await app.service.plug()
