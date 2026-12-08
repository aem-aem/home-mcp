import logging

import httpx
import pytest
import respx

from salfeld_mcp.config import ConfigError, load_settings
from salfeld_mcp.errors import PortalUnavailableError
from salfeld_mcp.logging_setup import SecretFilter
from salfeld_mcp.portal.client import PortalClient
from salfeld_mcp.server import _parse_args

from .conftest import BASE_URL, EMAIL, PASSWORD, SESSION

LOGGER = "salfeld_mcp.portal.api"
LOGIN_OK = {"sessionID": SESSION, "pcId": "dev1", "deviceType": 30, "isLocked": False}
DEVICE = "df5447d033beac94"


def mock_portal(router, mfa=False):
    router.post(f"{BASE_URL}login").respond(json=LOGIN_OK)
    router.get(f"{BASE_URL}login/mfa/status").respond(json={"enabled": mfa})
    router.post(f"{BASE_URL}login/logout").respond(200)


def make_client(settings, mode="calls", chars=500, **kw):
    from dataclasses import replace

    return PortalClient(replace(settings, trace_api=mode, trace_api_chars=chars), **kw)


def api_lines(caplog):
    return [r.getMessage() for r in caplog.records if r.name == LOGGER]


@pytest.fixture
def traced(caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    return caplog


# --- one line per call ----------------------------------------------------------------------------


@respx.mock(assert_all_called=False)
async def test_every_call_gets_one_line_with_method_path_status_and_time(
    respx_mock, settings, traced
):
    mock_portal(respx_mock)
    respx_mock.get(f"{BASE_URL}service/devices").respond(json=[{"deviceId": "x"}])
    client = make_client(settings)
    try:
        await client.get("service/devices")
    finally:
        await client.aclose()
    lines = api_lines(traced)
    assert any(
        line.startswith("api GET service/devices -> 200 in ") and " ms" in line for line in lines
    )


@respx.mock(assert_all_called=False)
async def test_login_mfa_check_and_logout_are_traced_too(respx_mock, settings, traced):
    mock_portal(respx_mock)
    respx_mock.get(f"{BASE_URL}service/devices").respond(json=[])
    client = make_client(settings)
    await client.get("service/devices")
    await client.aclose()
    text = "\n".join(api_lines(traced))
    assert "api POST login -> 200" in text
    assert "api GET login/mfa/status -> 200" in text
    assert "api GET service/devices -> 200" in text
    assert "api POST login/logout -> 200" in text
    order = [
        text.index(m)
        for m in ("POST login ", "login/mfa/status", "service/devices", "login/logout")
    ]
    assert order == sorted(order)


@respx.mock(assert_all_called=False)
async def test_the_device_is_shown_shortened_and_the_query_string_is_kept(
    respx_mock, settings, traced
):
    mock_portal(respx_mock)
    respx_mock.get(url__startswith=f"{BASE_URL}cbsettings").respond(json={})
    client = make_client(settings)
    try:
        await client.get("cbsettings", device_id=DEVICE, params={"key": ["blockTimesDevice", "x"]})
    finally:
        await client.aclose()
    [line] = [line for line in api_lines(traced) if "cbsettings" in line]
    assert f"[dev {DEVICE[:6]}…]" in line and DEVICE not in line
    assert "cbsettings?key=blockTimesDevice&key=x" in line


@respx.mock(assert_all_called=False)
async def test_every_retry_is_a_line_of_its_own(respx_mock, settings, traced):
    mock_portal(respx_mock)
    route = respx_mock.get(f"{BASE_URL}service/devices")
    route.side_effect = [httpx.Response(429), httpx.Response(503), httpx.Response(200, json=[])]

    async def no_wait(_):
        return None

    client = make_client(settings, sleep=no_wait)
    try:
        await client.get("service/devices")
    finally:
        await client.aclose()
    statuses = [line for line in api_lines(traced) if "service/devices" in line]
    assert [("429" in line, "503" in line, "200" in line) for line in statuses] == [
        (True, False, False),
        (False, True, False),
        (False, False, True),
    ]


@respx.mock(assert_all_called=False)
async def test_a_network_error_is_traced_even_though_no_response_came_back(
    respx_mock, settings, traced
):
    mock_portal(respx_mock)
    route = respx_mock.post(f"{BASE_URL}cbsettings")
    route.side_effect = httpx.ConnectError("secret detail that must not be logged")
    client = make_client(settings)
    try:
        with pytest.raises(PortalUnavailableError):
            await client.post("cbsettings", {"untilaction": 0}, device_id=DEVICE)
    finally:
        await client.aclose()
    line = next(line for line in api_lines(traced) if "cbsettings" in line)
    assert "-> ERROR ConnectError" in line
    assert "secret detail" not in line  # only the exception type, never its message


# --- what is never written ------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["calls", "bodies"])
@respx.mock(assert_all_called=False)
async def test_credentials_and_session_never_appear_in_any_mode(respx_mock, settings, traced, mode):
    mock_portal(respx_mock)
    respx_mock.post(f"{BASE_URL}cbsync/v2/statusinfo").respond(json={"totalSecondsToday": 5})
    client = make_client(settings, mode=mode)
    try:
        await client.post("cbsync/v2/statusinfo", {"browsertime": "x"}, device_id=DEVICE)
    finally:
        await client.aclose()
    everything = "\n".join(r.getMessage() for r in traced.records)
    for secret in (PASSWORD, EMAIL, SESSION):
        assert secret not in everything, f"{secret!r} leaked in mode {mode}"
    assert "X-sessionId" not in everything and "sessionID" not in everything


@respx.mock(assert_all_called=False)
async def test_login_bodies_are_never_shown_even_in_bodies_mode(respx_mock, settings, traced):
    mock_portal(respx_mock)
    respx_mock.get(f"{BASE_URL}service/devices").respond(json=[])
    client = make_client(settings, mode="bodies")
    try:
        await client.get("service/devices")
    finally:
        await client.aclose()
    login_lines = [line for line in api_lines(traced) if "login" in line]
    assert login_lines and all("req=" not in line and "resp=" not in line for line in login_lines)


# --- modes ----------------------------------------------------------------------------------------


@respx.mock(assert_all_called=False)
async def test_off_writes_nothing(respx_mock, settings, traced):
    mock_portal(respx_mock)
    respx_mock.get(f"{BASE_URL}service/devices").respond(json=[])
    client = make_client(settings, mode="off")
    try:
        await client.get("service/devices")
    finally:
        await client.aclose()
    assert api_lines(traced) == []


@respx.mock(assert_all_called=False)
async def test_calls_mode_shows_no_bodies(respx_mock, settings, traced):
    mock_portal(respx_mock)
    respx_mock.post(f"{BASE_URL}cbsync/v2/statusinfo").respond(json={"private": "child data"})
    client = make_client(settings, mode="calls")
    try:
        await client.post("cbsync/v2/statusinfo", {"browsertime": "t"}, device_id=DEVICE)
    finally:
        await client.aclose()
    text = "\n".join(api_lines(traced))
    assert "child data" not in text and "req=" not in text


@respx.mock(assert_all_called=False)
async def test_bodies_mode_adds_the_request_and_the_response(respx_mock, settings, traced):
    mock_portal(respx_mock)
    respx_mock.post(f"{BASE_URL}cbsync/v2/statusinfo").respond(json={"totalSecondsToday": 5})
    client = make_client(settings, mode="bodies")
    try:
        result = await client.post("cbsync/v2/statusinfo", {"browsertime": "t"}, device_id=DEVICE)
    finally:
        await client.aclose()
    assert result == {"totalSecondsToday": 5}  # reading the body for the trace did not consume it
    line = next(line for line in api_lines(traced) if "statusinfo" in line)
    assert 'req={"browsertime":"t"}' in line.replace(" ", "") or 'req={"browsertime": "t"}' in line
    assert "totalSecondsToday" in line and "resp=" in line


@respx.mock(assert_all_called=False)
async def test_bodies_are_shortened_to_the_configured_length(respx_mock, settings, traced):
    mock_portal(respx_mock)
    respx_mock.get(f"{BASE_URL}weblist").respond(json=[{"entry": "x" * 300}])
    client = make_client(settings, mode="bodies", chars=40)
    try:
        await client.get("weblist")
    finally:
        await client.aclose()
    line = next(line for line in api_lines(traced) if "weblist" in line)
    assert "x" * 300 not in line and "chars)" in line
    full = make_client(settings, mode="bodies", chars=0)
    try:
        await full.get("weblist")
    finally:
        await full.aclose()
    assert any("x" * 300 in line for line in api_lines(traced)[-3:])


@respx.mock(assert_all_called=False)
async def test_lines_go_to_the_logging_system_not_to_stdout(respx_mock, settings, capsys):
    mock_portal(respx_mock)
    respx_mock.get(f"{BASE_URL}service/devices").respond(json=[])
    client = make_client(settings)
    try:
        await client.get("service/devices")
    finally:
        await client.aclose()
    assert capsys.readouterr().out == ""  # stdout carries the MCP protocol


def test_the_secret_filter_still_masks_anything_registered(settings):
    redactor = SecretFilter([EMAIL, PASSWORD])
    assert PASSWORD not in redactor.redact(f"api POST x req={{'p':'{PASSWORD}'}}")


# --- configuration --------------------------------------------------------------------------------


ENV = {"SALFELD_EMAIL": EMAIL, "SALFELD_PASSWORD": PASSWORD}


def test_the_trace_is_off_by_default_with_500_characters_for_bodies(tmp_path):
    s = load_settings(ENV, env_file=tmp_path / "x")
    assert (s.trace_api, s.trace_api_chars) == ("off", 500)


@pytest.mark.parametrize("value", ["off", "calls", "bodies", " BODIES "])
def test_the_modes_are_read_from_the_environment(tmp_path, value):
    s = load_settings(
        {**ENV, "SALFELD_TRACE_API": value, "SALFELD_TRACE_API_CHARS": "0"}, env_file=tmp_path / "x"
    )
    assert s.trace_api == value.strip().lower() and s.trace_api_chars == 0


@pytest.mark.parametrize(
    "key,value",
    [
        ("SALFELD_TRACE_API", "verbose"),
        ("SALFELD_TRACE_API_CHARS", "-3"),
        ("SALFELD_TRACE_API_CHARS", "x"),
    ],
)
def test_invalid_values_name_the_variable(tmp_path, key, value):
    with pytest.raises(ConfigError, match=key):
        load_settings({**ENV, key: value}, env_file=tmp_path / "x")


def test_the_command_line_options():
    args = _parse_args([])
    assert (args.trace, args.trace_bodies, args.trace_chars) == (False, False, None)
    assert _parse_args(["--trace"]).trace is True
    assert _parse_args(["--trace-bodies"]).trace_bodies is True
    assert _parse_args(["--trace-chars", "80"]).trace_chars == 80
    with pytest.raises(SystemExit):
        _parse_args(["--trace-api", "bodies"])  # replaced by --trace / --trace-bodies


# --- nothing is printed unless the trace is on ----------------------------------------------------


@pytest.fixture
def stderr_logging(capsys):
    """Run setup_logging for real, as main() does, and give back what reached stderr."""
    from salfeld_mcp.logging_setup import setup_logging

    def configure(trace_api):
        setup_logging("INFO", secrets=[PASSWORD], trace_api=trace_api)

    yield configure
    logging.getLogger("salfeld_mcp").handlers.clear()
    logging.getLogger("salfeld_mcp.portal.api").setLevel(logging.NOTSET)


@pytest.mark.parametrize("mode,shown", [("off", False), ("calls", True), ("bodies", True)])
def test_the_call_lines_appear_on_stderr_only_when_tracing(stderr_logging, capsys, mode, shown):
    stderr_logging(mode)
    logging.getLogger("salfeld_mcp.portal.api").info("api GET service/devices -> 200 in 5 ms")
    logging.getLogger("salfeld_mcp.server").info("starting salfeld-mcp")  # ordinary logs stay
    captured = capsys.readouterr()
    assert captured.out == ""
    assert ("api GET service/devices" in captured.err) is shown
    assert "starting salfeld-mcp" in captured.err


def test_warnings_from_the_api_logger_are_never_hidden(stderr_logging, capsys):
    stderr_logging("off")
    logging.getLogger("salfeld_mcp.portal.api").warning("something is wrong")
    assert "something is wrong" in capsys.readouterr().err


def test_the_per_tool_total_is_part_of_the_trace(stderr_logging, capsys):
    from salfeld_mcp.tools.common import trace_log

    assert trace_log.name == "salfeld_mcp.portal.api"
    stderr_logging("off")
    trace_log.info("tool x: 1 portal call(s) in 3 ms")
    assert capsys.readouterr().err == ""
    stderr_logging("calls")
    trace_log.info("tool x: 1 portal call(s) in 3 ms")
    assert "tool x: 1 portal call(s)" in capsys.readouterr().err


# --- main() turns the options into settings -------------------------------------------------------


@pytest.fixture
def launched(monkeypatch, tmp_path):
    import os

    for key in list(os.environ):
        if key.startswith("SALFELD_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("SALFELD_ENV_FILE", str(tmp_path / "none.env"))
    monkeypatch.setenv("SALFELD_EMAIL", EMAIL)
    monkeypatch.setenv("SALFELD_PASSWORD", PASSWORD)
    seen = {}

    from salfeld_mcp import server

    def fake_build(settings, app=None):
        seen["settings"] = settings

        class Stub:
            def run(self, transport):
                seen["ran"] = transport

        return Stub()

    monkeypatch.setattr(server, "build_server", fake_build)
    return seen


@pytest.mark.parametrize(
    "argv,expected",
    [
        ([], "off"),
        (["--trace"], "calls"),
        (["--trace-bodies"], "bodies"),
        (["--trace", "--trace-bodies"], "bodies"),
    ],
)
def test_main_enables_the_trace_only_when_asked(launched, argv, expected):
    from salfeld_mcp import server

    server.main(argv)
    assert launched["settings"].trace_api == expected


def test_main_reads_the_environment_when_no_option_is_given(launched, monkeypatch):
    from salfeld_mcp import server

    monkeypatch.setenv("SALFELD_TRACE_API", "bodies")
    server.main([])
    assert launched["settings"].trace_api == "bodies"
    monkeypatch.setenv("SALFELD_TRACE_API", "off")
    server.main(["--trace"])  # the option wins over the variable
    assert launched["settings"].trace_api == "calls"


def test_main_applies_trace_chars_and_rejects_a_negative_value(launched, capsys):
    from salfeld_mcp import server

    server.main(["--trace-bodies", "--trace-chars", "80"])
    assert launched["settings"].trace_api_chars == 80
    with pytest.raises(SystemExit) as exc:
        server.main(["--trace-chars", "-1"])
    assert exc.value.code == 2 and "--trace-chars" in capsys.readouterr().err
