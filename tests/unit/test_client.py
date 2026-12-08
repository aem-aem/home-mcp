import logging

import httpx
import pytest
import respx

from salfeld_mcp.errors import (
    AuthError,
    MfaRequiredError,
    PortalUnavailableError,
    UnexpectedResponseError,
)
from salfeld_mcp.portal.client import USER_AGENT, PortalClient

from .conftest import BASE_URL, EMAIL, PASSWORD, SESSION

LOGIN_OK = {"sessionID": SESSION, "pcId": "dev1", "role": None, "deviceType": 30, "isLocked": False}


@pytest.fixture
def sleeps():
    return []


@pytest.fixture
async def client(settings, sleeps):
    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    c = PortalClient(settings, sleep=fake_sleep)
    yield c
    await c.aclose()


def mock_login(router, session=SESSION, mfa=False):
    login = router.post(f"{BASE_URL}login").respond(json={**LOGIN_OK, "sessionID": session})
    status = router.get(f"{BASE_URL}login/mfa/status").respond(json={"enabled": mfa})
    return login, status


@respx.mock(assert_all_called=False)
async def test_lazy_login_then_session_reused(respx_mock, client):
    login, _ = mock_login(respx_mock)
    route = respx_mock.get(f"{BASE_URL}service/devices").respond(json=[])
    assert login.call_count == 0
    await client.get("service/devices")
    await client.get("service/devices")
    assert login.call_count == 1
    assert route.call_count == 2
    sent = route.calls[0].request
    assert sent.headers["X-sessionId"] == SESSION
    assert sent.headers["User-Agent"] == USER_AGENT
    body = login.calls[0].request.content.decode()
    assert EMAIL in body and PASSWORD in body  # credentials only go to the login call


@respx.mock(assert_all_called=False)
async def test_device_header_only_when_requested(respx_mock, client):
    mock_login(respx_mock)
    route = respx_mock.post(f"{BASE_URL}cbsync/v2/statusinfo").respond(json={})
    await client.post("cbsync/v2/statusinfo", {"browsertime": "x"}, device_id="devA")
    assert route.calls[0].request.headers["X-pcId"] == "devA"
    dev = respx_mock.get(f"{BASE_URL}service/devices").respond(json=[])
    await client.get("service/devices")
    assert "X-pcId" not in dev.calls[0].request.headers


@respx.mock(assert_all_called=False)
async def test_401_triggers_single_relogin_then_succeeds(respx_mock, client):
    login, _ = mock_login(respx_mock)
    route = respx_mock.get(f"{BASE_URL}service/devices")
    route.side_effect = [httpx.Response(401), httpx.Response(200, json=[{"deviceId": "x"}])]
    assert await client.get("service/devices") == [{"deviceId": "x"}]
    assert login.call_count == 2
    assert route.call_count == 2


@respx.mock(assert_all_called=False)
async def test_second_401_raises_auth_error_without_looping(respx_mock, client):
    login, _ = mock_login(respx_mock)
    route = respx_mock.get(f"{BASE_URL}service/devices").respond(401)
    with pytest.raises(AuthError):
        await client.get("service/devices")
    assert login.call_count == 2
    assert route.call_count == 2


@respx.mock(assert_all_called=False)
async def test_mfa_header_on_401_raises_without_retry(respx_mock, client):
    login, _ = mock_login(respx_mock)
    respx_mock.get(f"{BASE_URL}service/devices").respond(401, headers={"X-Mfa-Required": "1"})
    with pytest.raises(MfaRequiredError):
        await client.get("service/devices")
    assert login.call_count == 1


@respx.mock(assert_all_called=False)
async def test_mfa_enabled_at_login_is_refused(respx_mock, client):
    mock_login(respx_mock, mfa=True)
    with pytest.raises(MfaRequiredError):
        await client.get("service/devices")


@respx.mock(assert_all_called=False)
async def test_bad_credentials(respx_mock, client):
    respx_mock.post(f"{BASE_URL}login").respond(401)
    with pytest.raises(AuthError) as exc:
        await client.get("service/devices")
    assert PASSWORD not in str(exc.value) and EMAIL not in str(exc.value)


@respx.mock(assert_all_called=False)
async def test_login_without_session_id_is_unexpected(respx_mock, client):
    respx_mock.post(f"{BASE_URL}login").respond(json={"pcId": "x"})
    with pytest.raises(UnexpectedResponseError) as exc:
        await client.get("service/devices")
    assert exc.value.field == "sessionID"


@respx.mock(assert_all_called=False)
async def test_get_retries_on_5xx_with_backoff(respx_mock, client, sleeps):
    mock_login(respx_mock)
    route = respx_mock.get(f"{BASE_URL}service/devices")
    route.side_effect = [httpx.Response(503), httpx.Response(502), httpx.Response(200, json=[])]
    assert await client.get("service/devices") == []
    assert route.call_count == 3
    assert sleeps == [0.5, 1.5]


@respx.mock(assert_all_called=False)
async def test_get_gives_up_after_two_retries(respx_mock, client):
    mock_login(respx_mock)
    route = respx_mock.get(f"{BASE_URL}service/devices").respond(503)
    with pytest.raises(PortalUnavailableError):
        await client.get("service/devices")
    assert route.call_count == 3


@respx.mock(assert_all_called=False)
async def test_get_retries_on_429_and_network_errors(respx_mock, client, sleeps):
    mock_login(respx_mock)
    route = respx_mock.get(f"{BASE_URL}service/devices")
    route.side_effect = [
        httpx.ConnectError("boom"),
        httpx.Response(429),
        httpx.Response(200, json=[]),
    ]
    assert await client.get("service/devices") == []
    assert len(sleeps) == 2


@respx.mock(assert_all_called=False)
async def test_post_is_never_retried(respx_mock, client, sleeps):
    mock_login(respx_mock)
    route = respx_mock.post(f"{BASE_URL}cbsettings").respond(503)
    with pytest.raises(PortalUnavailableError):
        await client.post("cbsettings", {"untilaction": 0}, device_id="d")
    assert route.call_count == 1
    assert sleeps == []


@respx.mock(assert_all_called=False)
async def test_post_network_error_not_retried(respx_mock, client):
    mock_login(respx_mock)
    route = respx_mock.post(f"{BASE_URL}cbsettings").mock(side_effect=httpx.ReadTimeout("t"))
    with pytest.raises(PortalUnavailableError):
        await client.post("cbsettings", {}, device_id="d")
    assert route.call_count == 1


@respx.mock(assert_all_called=False)
async def test_non_json_body_is_unexpected(respx_mock, client):
    mock_login(respx_mock)
    respx_mock.get(f"{BASE_URL}service/devices").respond(200, content=b"<html>")
    with pytest.raises(UnexpectedResponseError):
        await client.get("service/devices")


@respx.mock(assert_all_called=False)
async def test_aclose_logs_out_and_never_raises(respx_mock, settings):
    mock_login(respx_mock)
    logout = respx_mock.post(f"{BASE_URL}login/logout").respond(200)
    respx_mock.get(f"{BASE_URL}service/devices").respond(json=[])
    c = PortalClient(settings)
    await c.get("service/devices")
    await c.aclose()
    assert logout.call_count == 1
    assert logout.calls[0].request.headers["X-sessionId"] == SESSION
    assert SESSION in logout.calls[0].request.content.decode()

    respx_mock.post(f"{BASE_URL}login/logout").mock(side_effect=httpx.ConnectError("down"))
    c2 = PortalClient(settings)
    await c2.get("service/devices")
    await c2.aclose()  # must not raise


@respx.mock(assert_all_called=False)
async def test_logs_never_contain_secrets(respx_mock, client, caplog):
    mock_login(respx_mock)
    respx_mock.get(f"{BASE_URL}service/devices").respond(json=[])
    with caplog.at_level(logging.DEBUG):
        await client.get("service/devices")
    text = caplog.text
    assert PASSWORD not in text and EMAIL not in text and SESSION not in text


@respx.mock(assert_all_called=False)
async def test_post_is_retried_on_429_because_nothing_was_applied(respx_mock, client, sleeps):
    mock_login(respx_mock)
    route = respx_mock.post(f"{BASE_URL}cbsync/allusers/extension")
    route.side_effect = [
        httpx.Response(429),
        httpx.Response(429),
        httpx.Response(200, json={"extTime": 5}),
    ]
    assert await client.post("cbsync/allusers/extension", {"extTime": 5}, device_id="d") == {
        "extTime": 5
    }
    assert route.call_count == 3
    assert sleeps == [2.0, 5.0]


@respx.mock(assert_all_called=False)
async def test_429_retry_after_header_is_honoured_and_capped(respx_mock, client, sleeps):
    mock_login(respx_mock)
    route = respx_mock.get(f"{BASE_URL}service/devices")
    route.side_effect = [
        httpx.Response(429, headers={"Retry-After": "7"}),
        httpx.Response(429, headers={"Retry-After": "9999"}),
        httpx.Response(429, headers={"Retry-After": "soon"}),
        httpx.Response(200, json=[]),
    ]
    assert await client.get("service/devices") == []
    assert sleeps == [7.0, 30.0, 10.0]  # numeric, capped, then default for a bad header


@respx.mock(assert_all_called=False)
async def test_persistent_429_gives_up_after_three_waits(respx_mock, client, sleeps):
    mock_login(respx_mock)
    route = respx_mock.post(f"{BASE_URL}cbsettings").respond(429)
    with pytest.raises(PortalUnavailableError) as exc:
        await client.post("cbsettings", {"untilaction": 0}, device_id="d")
    assert route.call_count == 4  # first try + 3 retries
    assert sleeps == [2.0, 5.0, 10.0]
    assert "429" in str(exc.value)


@respx.mock(assert_all_called=False)
async def test_429_and_5xx_use_separate_budgets_for_get(respx_mock, client, sleeps):
    mock_login(respx_mock)
    route = respx_mock.get(f"{BASE_URL}service/devices")
    route.side_effect = [
        httpx.Response(503),
        httpx.Response(429),
        httpx.Response(503),
        httpx.Response(200, json=[]),
    ]
    assert await client.get("service/devices") == []
    assert sleeps == [0.5, 2.0, 1.5]


@respx.mock(assert_all_called=False)
async def test_post_5xx_is_still_never_retried(respx_mock, client, sleeps):
    mock_login(respx_mock)
    route = respx_mock.post(f"{BASE_URL}cbsettings").respond(502)
    with pytest.raises(PortalUnavailableError):
        await client.post("cbsettings", {}, device_id="d")
    assert route.call_count == 1 and sleeps == []
