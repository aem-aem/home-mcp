import json

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from ariston_mcp.errors import GatewayError, UnexpectedResponseError

from .conftest import make_settings
from .fakes import GATEWAY, PASSWORD, TOKEN, USER


async def status(server):
    result = await server.call_tool("get_status", {})
    return json.loads(result.content[0].text)


async def test_reports_mode_heating_and_ready_showers(server, portal):
    portal.mode, portal.heating, portal.available = 1, True, 3
    assert await status(server) == {
        "mode": {"name": "MANUAL", "code": 1},
        "heating": True,
        "showers_ready": 3,
    }


async def test_program_mode_and_not_heating(server, portal):
    out = await status(server)
    assert out["mode"] == {"name": "PROGRAM", "code": 5} and out["heating"] is False


async def test_an_unknown_mode_code_is_returned_raw_not_an_error(server, portal):
    portal.mode = 42
    assert (await status(server))["mode"] == {"name": "unknown", "code": 42}


async def test_it_takes_exactly_one_request_once_logged_in(server, portal):
    await status(server)
    assert [c[:2] for c in portal.calls] == [
        ("POST", "accounts/login"),
        ("GET", f"velis/medPlantData/{GATEWAY}"),
    ]
    await status(server)
    assert len(portal.calls) == 3  # second call: the session and the gateway are reused


@pytest.mark.parametrize("missing", ["mode", "heatReq", "avShw"])
async def test_a_missing_field_is_named(server, portal, missing):
    data = {"mode": 5, "heatReq": False, "avShw": 1}
    del data[missing]
    portal.main_override = data
    with pytest.raises(ToolError) as exc:
        await server.call_tool("get_status", {})
    assert missing in str(exc.value) and "velis/medPlantData" in str(exc.value)
    assert GATEWAY not in str(exc.value)


@pytest.mark.parametrize(
    "bad",
    [
        {"mode": True, "heatReq": False, "avShw": 1},
        {"mode": 5, "heatReq": 1, "avShw": 1},
        {"mode": 5, "heatReq": False, "avShw": "2"},
    ],
)
async def test_wrongly_typed_fields_are_refused(server, portal, bad):
    portal.main_override = bad
    with pytest.raises(ToolError, match="Réponse inattendue"):
        await server.call_tool("get_status", {})


async def test_tool_is_read_only(server):
    tool = next(t for t in await server.list_tools() if t.name == "get_status")
    assert tool.annotations.read_only_hint is True


async def test_no_secret_in_the_output(server, portal):
    result = await server.call_tool("get_status", {})
    text = json.dumps(result.content[0].text)
    for secret in (USER, PASSWORD, TOKEN, GATEWAY):
        assert secret not in text


async def test_a_silent_portal_is_reported_without_secrets(server, portal, sleeps):
    portal.transport_errors["accounts/login"] = 5
    with pytest.raises(ToolError) as exc:
        await server.call_tool("get_status", {})
    assert "indisponible" in str(exc.value)
    assert USER not in str(exc.value) and PASSWORD not in str(exc.value)


async def test_refused_credentials_are_reported_without_secrets(settings, make_app):
    from dataclasses import replace

    from ariston_mcp.server import build_server

    app, s = make_app(replace(settings, password="wrong-password"))
    server = build_server(s, app)
    with pytest.raises(ToolError) as exc:
        await server.call_tool("get_status", {})
    assert "identifiants" in str(exc.value) and "wrong-password" not in str(exc.value)


# --- gateway discovery ----------------------------------------------------------------------


async def discovery_app(tmp_path, make_app):
    return make_app(make_settings(tmp_path, ARISTON_GATEWAY_ID=""))[0]


async def test_a_single_installation_is_discovered_once(tmp_path, make_app, portal):
    app = await discovery_app(tmp_path, make_app)
    assert await app.service.gateway() == GATEWAY
    assert await app.service.gateway() == GATEWAY
    assert portal.reads() == ["velis/plants"]  # asked once only


async def test_a_configured_gateway_needs_no_discovery_call(app, portal):
    await app.service.status()
    assert "velis/plants" not in portal.reads()


async def test_no_installation_is_an_error(tmp_path, make_app, portal):
    portal.plants = []
    app = await discovery_app(tmp_path, make_app)
    with pytest.raises(GatewayError, match="Aucune installation"):
        await app.service.gateway()


async def test_several_installations_are_listed_without_full_ids(tmp_path, make_app, portal):
    portal.plants = [{"gw": GATEWAY, "name": "Maison"}, {"gw": "112233445566", "name": "Studio"}]
    app = await discovery_app(tmp_path, make_app)
    with pytest.raises(GatewayError) as exc:
        await app.service.gateway()
    message = str(exc.value)
    assert "Maison" in message and "Studio" in message and "ARISTON_GATEWAY_ID" in message
    assert GATEWAY not in message and "112233445566" not in message


async def test_a_plant_without_gateway_is_an_unexpected_response(tmp_path, make_app, portal):
    portal.plants = [{"name": "x"}]
    app = await discovery_app(tmp_path, make_app)
    with pytest.raises(UnexpectedResponseError, match="gw"):
        await app.service.gateway()
