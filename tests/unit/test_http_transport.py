import asyncio
import socket
from dataclasses import replace

import httpx2
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from salfeld_mcp.config import load_settings
from salfeld_mcp.context import AppContext
from salfeld_mcp.errors import ConfigError
from salfeld_mcp.http_app import (
    BearerAuthMiddleware,
    build_http_app,
    check_exposure,
    is_loopback,
)
from salfeld_mcp.logging_setup import SecretFilter
from salfeld_mcp.server import _parse_args, build_server

from .fakes import STATUS, FakeClient, device

TOKEN = "a-long-enough-secret-token"
ENV = {"SALFELD_EMAIL": "parent@example.com", "SALFELD_PASSWORD": "s3cret-pass"}


def settings_with(tmp_path, **extra):
    return load_settings({**ENV, **extra}, env_file=tmp_path / "none.env")


# --- configuration -----------------------------------------------------------------------------


def test_defaults_keep_stdio_and_loopback(tmp_path):
    s = settings_with(tmp_path)
    assert (s.transport, s.host, s.port, s.mcp_token) == ("stdio", "127.0.0.1", 8000, None)


def test_http_settings_are_read_from_the_environment(tmp_path):
    s = settings_with(
        tmp_path,
        SALFELD_MCP_TRANSPORT="streamable-http",
        SALFELD_MCP_HOST="0.0.0.0",
        SALFELD_MCP_PORT="9001",
        SALFELD_MCP_TOKEN=TOKEN,
        SALFELD_MCP_ALLOWED_HOSTS="pc.local:9001, 10.0.0.2:9001",
    )
    assert s.transport == "streamable-http" and s.host == "0.0.0.0" and s.port == 9001
    assert s.allowed_hosts == ("pc.local:9001", "10.0.0.2:9001")
    assert TOKEN in s.secrets  # so it is masked in the logs


def test_token_is_never_in_repr(tmp_path):
    assert TOKEN not in repr(settings_with(tmp_path, SALFELD_MCP_TOKEN=TOKEN))


@pytest.mark.parametrize(
    "key,value,match",
    [
        ("SALFELD_MCP_TRANSPORT", "websocket", "SALFELD_MCP_TRANSPORT"),
        ("SALFELD_MCP_PORT", "0", "SALFELD_MCP_PORT"),
        ("SALFELD_MCP_PORT", "70000", "SALFELD_MCP_PORT"),
        ("SALFELD_MCP_PORT", "abc", "SALFELD_MCP_PORT"),
        ("SALFELD_MCP_TOKEN", "short", "au moins 16"),
    ],
)
def test_invalid_http_settings_name_the_variable(tmp_path, key, value, match):
    with pytest.raises(ConfigError, match=match) as exc:
        settings_with(tmp_path, **{key: value})
    assert value not in str(exc.value) or key == "SALFELD_MCP_TRANSPORT"


def test_command_line_arguments():
    args = _parse_args(["--transport", "streamable-http", "--host", "0.0.0.0", "--port", "9000"])
    assert (args.transport, args.host, args.port) == ("streamable-http", "0.0.0.0", 9000)
    assert _parse_args([]).transport is None  # not set: the environment / default applies
    with pytest.raises(SystemExit):
        _parse_args(["--transport", "carrier-pigeon"])


# --- exposure rule -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "host,loop",
    [
        ("127.0.0.1", True),
        ("127.1.2.3", True),
        ("::1", True),
        ("[::1]", True),
        ("localhost", True),
        ("LOCALHOST", True),
        ("0.0.0.0", False),
        ("192.168.1.20", False),
        ("::", False),
        ("my-pc.local", False),
    ],
)
def test_loopback_detection(host, loop):
    assert is_loopback(host) is loop


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.20", "::", "my-pc.local"])
def test_non_loopback_without_token_is_refused(tmp_path, host):
    s = settings_with(tmp_path, SALFELD_MCP_HOST=host)
    with pytest.raises(ConfigError, match="SALFELD_MCP_TOKEN est obligatoire"):
        check_exposure(s)


def test_non_loopback_with_token_is_allowed_without_warning(tmp_path):
    s = settings_with(tmp_path, SALFELD_MCP_HOST="0.0.0.0", SALFELD_MCP_TOKEN=TOKEN)
    assert check_exposure(s) == []


def test_loopback_without_token_starts_with_a_warning(tmp_path):
    warnings = check_exposure(settings_with(tmp_path))
    assert len(warnings) == 1 and "aucun jeton" in warnings[0]


def test_loopback_with_token_has_no_warning(tmp_path):
    assert check_exposure(settings_with(tmp_path, SALFELD_MCP_TOKEN=TOKEN)) == []


def test_token_is_masked_by_the_log_filter(tmp_path):
    s = settings_with(tmp_path, SALFELD_MCP_TOKEN=TOKEN)
    assert TOKEN not in SecretFilter(s.secrets).redact(f"header was Bearer {TOKEN}")


# --- the middleware itself (no network) ----------------------------------------------------------


async def call_middleware(headers, scope_type="http"):
    sent = []
    reached = []

    async def app(scope, receive, send):
        reached.append(scope["type"])

    async def receive():
        return {"type": "http.request"}

    async def send(message):
        sent.append(message)

    mw = BearerAuthMiddleware(app, TOKEN)
    await mw({"type": scope_type, "headers": headers}, receive, send)
    status = next((m["status"] for m in sent if m["type"] == "http.response.start"), None)
    return status, reached


@pytest.mark.parametrize(
    "headers",
    [
        [],
        [(b"authorization", b"Bearer wrong-token-value-here")],
        [(b"authorization", b"Basic " + TOKEN.encode())],
        [(b"authorization", TOKEN.encode())],
        [(b"authorization", b"Bearer ")],
        [(b"authorization", b"Bearer " + TOKEN.encode() + b"x")],
        [(b"authorization", b"Bearer " + TOKEN.encode()[:-1])],
    ],
)
async def test_bad_or_missing_credentials_get_401_and_never_reach_the_app(headers):
    status, reached = await call_middleware(headers)
    assert status == 401 and reached == []


@pytest.mark.parametrize("scheme", [b"Bearer", b"bearer", b"BEARER"])
async def test_good_token_passes_whatever_the_scheme_case(scheme):
    status, reached = await call_middleware([(b"authorization", scheme + b" " + TOKEN.encode())])
    assert status is None and reached == ["http"]


async def test_header_name_is_case_insensitive():
    status, reached = await call_middleware([(b"Authorization", b"Bearer " + TOKEN.encode())])
    assert reached == ["http"]


async def test_lifespan_events_are_not_blocked():
    status, reached = await call_middleware([], scope_type="lifespan")
    assert reached == ["lifespan"]


# --- end to end: a real server on a real socket and a real MCP client ----------------


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class RunningServer:
    def __init__(self, settings):
        client = FakeClient(
            {
                ("GET", "service/devices"): [device()],
                ("POST", "cbsync/v2/statusinfo"): STATUS,
            }
        )
        app = build_http_app(
            build_server(settings, AppContext.create(settings, client=client)), settings
        )
        config = uvicorn.Config(
            app, host="127.0.0.1", port=settings.port, log_level="error", lifespan="on"
        )
        self.server = uvicorn.Server(config)
        self.url = f"http://127.0.0.1:{settings.port}/mcp"

    async def __aenter__(self):
        self.task = asyncio.create_task(self.server.serve())
        for _ in range(200):
            if self.server.started:
                return self
            await asyncio.sleep(0.05)
        raise RuntimeError("server did not start")

    async def __aexit__(self, *exc):
        self.server.should_exit = True
        await self.task


async def list_tools(url, token=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    http = httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(10, read=30))
    async with (
        http,
        streamable_http_client(url, http_client=http) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        tools = (await session.list_tools()).tools
        status = await session.call_tool("get_device_status", {})
        return sorted(t.name for t in tools), status


async def test_real_server_without_token_serves_tools_over_http(settings):
    s = replace(settings, port=free_port(), mcp_token=None)
    async with RunningServer(s) as running:
        names, status = await list_tools(running.url)
    assert "list_devices" in names and "set_extension" in names
    assert "1 h 05 min" in status.content[0].text


async def test_real_server_with_token_rejects_missing_and_wrong_tokens(settings):
    s = replace(settings, port=free_port(), mcp_token=TOKEN)
    async with RunningServer(s) as running:
        async with httpx2.AsyncClient() as http:
            for headers in ({}, {"Authorization": "Bearer nope-nope-nope-nope"}):
                r = await http.post(running.url, headers=headers, json={})
                assert r.status_code == 401, headers
        names, status = await list_tools(running.url, token=TOKEN)
    assert "list_devices" in names


async def test_read_only_setting_applies_over_http(settings):
    s = replace(settings, port=free_port(), read_only=True)
    async with RunningServer(s) as running:
        names, _ = await list_tools(running.url)
    assert "set_extension" not in names and "list_devices" in names


# --- main(): arguments, refusal and start-up, uvicorn replaced by a recorder ------------


@pytest.fixture
def launched(monkeypatch, tmp_path):
    """Run main() against a clean environment; record what would be served."""
    for key in list(__import__("os").environ):
        if key.startswith(("SALFELD_", "LLM_")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("SALFELD_ENV_FILE", str(tmp_path / "none.env"))
    monkeypatch.setenv("SALFELD_EMAIL", "parent@example.com")
    monkeypatch.setenv("SALFELD_PASSWORD", "s3cret-pass")
    calls = {}

    def fake_run(app, host, port, log_level):
        calls["served"] = (app, host, port)

    monkeypatch.setattr(uvicorn, "run", fake_run)
    return calls


def test_main_serves_http_on_loopback_by_default_without_a_token(launched, capsys):
    from salfeld_mcp import server

    server.main(["--transport", "streamable-http"])
    _, host, port = launched["served"]
    assert (host, port) == ("127.0.0.1", 8000)


def test_main_applies_host_and_port_arguments_over_the_environment(launched, monkeypatch):
    from salfeld_mcp import server

    monkeypatch.setenv("SALFELD_MCP_PORT", "9999")
    monkeypatch.setenv("SALFELD_MCP_TOKEN", TOKEN)
    server.main(["--transport", "streamable-http", "--host", "0.0.0.0", "--port", "8123"])
    app, host, port = launched["served"]
    assert (host, port) == ("0.0.0.0", 8123)
    assert isinstance(app, BearerAuthMiddleware)  # the token protects the served app


def test_main_refuses_a_network_host_without_a_token(launched, capsys):
    from salfeld_mcp import server

    with pytest.raises(SystemExit) as exc:
        server.main(["--transport", "streamable-http", "--host", "0.0.0.0"])
    assert exc.value.code == 2
    assert "SALFELD_MCP_TOKEN est obligatoire" in capsys.readouterr().err
    assert "served" not in launched  # nothing was started


def test_main_rejects_a_bad_port_without_starting(launched, capsys):
    from salfeld_mcp import server

    with pytest.raises(SystemExit) as exc:
        server.main(["--transport", "streamable-http", "--port", "70000"])
    assert exc.value.code == 2 and "served" not in launched


def test_main_environment_can_select_http(launched, monkeypatch):
    from salfeld_mcp import server

    monkeypatch.setenv("SALFELD_MCP_TRANSPORT", "streamable-http")
    server.main([])
    assert "served" in launched


def test_main_without_arguments_still_means_stdio(launched, monkeypatch):
    from salfeld_mcp import server

    ran = []
    monkeypatch.setattr(
        server.MCPServer, "run", lambda self, transport="stdio", **kw: ran.append(transport)
    )
    server.main([])
    assert ran == ["stdio"] and "served" not in launched
