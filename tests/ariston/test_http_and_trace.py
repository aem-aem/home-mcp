import asyncio
import logging
import socket
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from ariston_mcp.server import TOKEN_ENV, _parse_args, build_server
from mcp_kit.errors import ConfigError
from mcp_kit.http_app import BearerAuthMiddleware, build_http_app, check_exposure

from .fakes import GATEWAY, PASSWORD, TOKEN, USER

SECRET_TOKEN = "a-long-enough-secret-token"


# --- exposure rule --------------------------------------------------------------------------


def test_listening_off_loopback_without_a_token_is_refused_and_names_the_variable(settings):
    with pytest.raises(ConfigError, match=TOKEN_ENV):
        check_exposure(replace(settings, host="0.0.0.0"), token_env=TOKEN_ENV)


def test_loopback_without_a_token_only_warns(settings):
    warnings = check_exposure(settings, token_env=TOKEN_ENV)
    assert len(warnings) == 1 and TOKEN_ENV in warnings[0]


def test_a_token_allows_exposure(settings):
    s = replace(settings, host="0.0.0.0", mcp_token=SECRET_TOKEN)
    assert check_exposure(s, token_env=TOKEN_ENV) == []


def test_the_http_app_is_protected_when_a_token_is_set(settings, app):
    s = replace(settings, mcp_token=SECRET_TOKEN)
    assert isinstance(build_http_app(build_server(s, app), s), BearerAuthMiddleware)
    assert not isinstance(
        build_http_app(build_server(settings, app), settings), BearerAuthMiddleware
    )


def test_command_line_options():
    args = _parse_args(["--transport", "streamable-http", "--port", "9000", "--trace-bodies"])
    assert (args.transport, args.port, args.trace_bodies) == ("streamable-http", 9000, True)
    assert _parse_args(["--trace"]).trace is True and _parse_args([]).transport is None
    with pytest.raises(SystemExit):
        _parse_args(["--transport", "carrier-pigeon"])


# --- a real HTTP round trip -----------------------------------------------------------------


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def test_the_server_answers_over_http_and_rejects_a_bad_token(settings, make_app, portal):
    s = replace(settings, port=free_port(), mcp_token=SECRET_TOKEN)
    app, s = make_app(s)
    config = uvicorn.Config(
        build_http_app(build_server(s, app), s),
        host="127.0.0.1",
        port=s.port,
        log_level="error",
        lifespan="on",
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    try:
        for _ in range(200):
            if server.started:
                break
            await asyncio.sleep(0.05)
        url = f"http://127.0.0.1:{s.port}/mcp"
        async with httpx2.AsyncClient() as http:
            assert (await http.post(url, json={})).status_code == 401
            r = await http.post(
                url, headers={"Authorization": "Bearer nope-nope-nope-nope"}, json={}
            )
            assert r.status_code == 401
        http = httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {SECRET_TOKEN}"}, timeout=httpx2.Timeout(10, read=30)
        )
        async with (
            http,
            streamable_http_client(url, http_client=http) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            names = sorted(t.name for t in (await session.list_tools()).tools)
            status = await session.call_tool("get_status", {})
        assert names == ["get_status", "set_manual_mode"]
        assert '"PROGRAM"' in status.content[0].text
    finally:
        server.should_exit = True
        await task


# --- the call trace -------------------------------------------------------------------------


API_LOGGER = "ariston_mcp.portal.api"


def lines(caplog):
    return [r.getMessage() for r in caplog.records if r.name == API_LOGGER]


async def test_the_trace_is_silent_by_default(server, portal, caplog):
    caplog.set_level(logging.INFO, logger=API_LOGGER)
    await server.call_tool("get_status", {})
    # the hooks are not even installed, but the per-tool total goes to the same (muted) logger
    assert [line for line in lines(caplog) if line.startswith("api ")] == []


async def test_calls_mode_traces_each_request_and_the_tool_total(settings, make_app, caplog):
    app, s = make_app(settings, trace_api="calls")
    server = build_server(s, app)
    caplog.set_level(logging.INFO, logger=API_LOGGER)
    await server.call_tool("get_status", {})
    out = lines(caplog)
    assert any(line.startswith("api POST accounts/login -> 200") for line in out)
    assert any(line.startswith("api GET velis/medPlantData/") and "-> 200" in line for line in out)
    assert any(line.startswith("tool get_status: 2 portal call(s)") for line in out)


async def test_login_is_never_traced_with_a_body_and_secrets_never_appear(
    settings, make_app, caplog, capsys
):
    from mcp_kit.logging_setup import setup_logging

    setup_logging("ariston_mcp", API_LOGGER, "INFO", settings.secrets + (TOKEN,), "bodies")
    try:
        app, s = make_app(settings, trace_api="bodies")
        server = build_server(s, app)
        await server.call_tool("get_status", {})
        await server.call_tool("set_manual_mode", {"showers": 2, "confirm": True})
    finally:
        logging.getLogger("ariston_mcp").handlers.clear()
        logging.getLogger("mcp_kit").handlers.clear()
        logging.getLogger(API_LOGGER).setLevel(logging.NOTSET)
    err = capsys.readouterr().err
    assert "api POST accounts/login" in err and "api GET velis/medPlantData/" in err
    assert "req=" in err and "resp=" in err  # bodies of the data calls
    login_line = next(x for x in err.splitlines() if "accounts/login" in x)
    assert "req=" not in login_line and "resp=" not in login_line
    for secret in (USER, PASSWORD, TOKEN, GATEWAY):
        assert secret not in err
    assert "***" in err  # the gateway in the paths is masked


# --- the shared kit stays generic -----------------------------------------------------------


def test_mcp_kit_knows_nothing_about_a_particular_portal():
    root = Path(__file__).parents[2] / "src" / "mcp_kit"
    for path in root.glob("*.py"):
        text = path.read_text().lower()
        assert "salfeld" not in text and "ariston" not in text, path.name
