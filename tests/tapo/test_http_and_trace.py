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

from mcp_kit.errors import ConfigError
from mcp_kit.http_app import BearerAuthMiddleware, build_http_app, check_exposure
from tapo_mcp.server import TOKEN_ENV, _parse_args, build_server

from .fakes import DEVICE_ID, MAC, PASSWORD, TOKEN, USER

SECRET_TOKEN = "a-long-enough-secret-token"
API_LOGGER = "tapo_mcp.cloud.api"


# --- exposure ----------------------------------------------------------------------------------


def test_listening_off_loopback_without_a_token_is_refused_and_names_the_variable(settings):
    with pytest.raises(ConfigError, match=TOKEN_ENV):
        check_exposure(replace(settings, host="0.0.0.0"), token_env=TOKEN_ENV)


def test_loopback_without_a_token_only_warns(settings):
    warnings = check_exposure(settings, token_env=TOKEN_ENV)
    assert len(warnings) == 1 and TOKEN_ENV in warnings[0]


def test_the_http_app_is_protected_when_a_token_is_set(settings, app):
    s = replace(settings, mcp_token=SECRET_TOKEN)
    assert isinstance(build_http_app(build_server(s, app), s), BearerAuthMiddleware)


def test_command_line_options():
    args = _parse_args(["--transport", "streamable-http", "--port", "9002", "--trace-bodies"])
    assert (args.transport, args.port, args.trace_bodies) == ("streamable-http", 9002, True)
    assert _parse_args(["--trace"]).trace is True and _parse_args([]).transport is None
    with pytest.raises(SystemExit):
        _parse_args(["--transport", "carrier-pigeon"])


# --- a real HTTP round trip --------------------------------------------------------------------


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def test_the_server_answers_over_http_and_rejects_a_bad_token(settings, make_app, cloud):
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
            timer = await session.call_tool("get_timer", {})
        assert names == ["get_status", "get_timer", "set_status", "set_timer"]
        assert '"timer"' in timer.content[0].text
    finally:
        server.should_exit = True
        await task


# --- the call trace ----------------------------------------------------------------------------


def lines(caplog):
    return [r.getMessage() for r in caplog.records if r.name == API_LOGGER]


async def test_the_trace_is_silent_by_default(server, cloud, caplog):
    caplog.set_level(logging.INFO, logger=API_LOGGER)
    await server.call_tool("get_timer", {})
    assert [line for line in lines(caplog) if line.startswith("api ")] == []


async def test_calls_mode_traces_each_request_and_the_tool_total(settings, make_app, cloud, caplog):
    app, s = make_app(settings, trace_api="calls")
    server = build_server(s, app)
    caplog.set_level(logging.INFO, logger=API_LOGGER)
    await server.call_tool("get_timer", {})
    out = lines(caplog)
    assert any(line.startswith("api POST api/v2/account/login -> 200") for line in out)
    assert any(line.startswith("api POST api/v2/common/passthrough -> 200") for line in out)
    assert any(line.startswith("tool get_timer: 4 portal call(s)") for line in out)


async def test_the_trace_never_shows_the_token_in_the_path(settings, make_app, cloud, caplog):
    app, s = make_app(settings, trace_api="calls")
    server = build_server(s, app)
    caplog.set_level(logging.INFO, logger=API_LOGGER)
    await server.call_tool("get_timer", {})
    text = "\n".join(lines(caplog))
    assert "token=" not in text and TOKEN not in text and "?" not in text


async def test_bodies_mode_never_leaks_a_secret_nor_logs_the_login(
    settings, make_app, cloud, capsys
):
    from mcp_kit.logging_setup import setup_logging

    setup_logging("tapo_mcp", API_LOGGER, "INFO", settings.secrets, "bodies")
    try:
        app, s = make_app(settings, trace_api="bodies")
        server = build_server(s, app)
        await server.call_tool("get_status", {})
        await server.call_tool("set_status", {"state": "on", "confirm": True})
    finally:
        logging.getLogger("tapo_mcp").handlers.clear()
        logging.getLogger("mcp_kit").handlers.clear()
        logging.getLogger(API_LOGGER).setLevel(logging.NOTSET)
    err = capsys.readouterr().err
    assert "api POST api/v2/account/login" in err and "api POST api/v2/common/passthrough" in err
    assert "req=" in err and "resp=" in err  # bodies of the plug calls
    login_line = next(x for x in err.splitlines() if "account/login" in x)
    assert "req=" not in login_line and "resp=" not in login_line
    for secret in (USER, PASSWORD, TOKEN, DEVICE_ID, MAC, "192.168.1.50", "TXlXaWZp", "4800"):
        assert secret not in err
    assert "***" in err  # the id of the plug, the token... are masked


# --- the shared kit stays generic --------------------------------------------------------------


def test_mcp_kit_knows_nothing_about_a_particular_portal():
    root = Path(__file__).parents[2] / "src" / "mcp_kit"
    for path in root.glob("*.py"):
        text = path.read_text().lower()
        assert not any(word in text for word in ("salfeld", "ariston", "tapo", "tplink")), path.name


def test_the_ca_bundle_ships_with_the_package_and_holds_only_authorities():
    from cryptography import x509

    from tapo_mcp.client import tplink_ssl_context

    pem = (Path(__file__).parents[2] / "src" / "tapo_mcp" / "certs" / "tplink-ca.pem").read_bytes()
    certs = x509.load_pem_x509_certificates(pem)
    assert len(certs) == 3
    for cert in certs:
        assert cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca is True
    assert tplink_ssl_context().verify_mode.name == "CERT_REQUIRED"
