import pytest

from ariston_mcp.client import RATE_LIMIT_DELAYS, USER_AGENT
from ariston_mcp.errors import AuthError, PortalUnavailableError

from .fakes import GATEWAY, PASSWORD, TOKEN, USER

MAIN = f"velis/medPlantData/{GATEWAY}"
MODE = f"velis/medPlantData/{GATEWAY}/mode"


async def test_login_body_header_and_honest_user_agent(app, portal):
    await app.client.get(MAIN)
    assert portal.calls[0] == ("POST", "accounts/login", {"usr": USER, "pwd": PASSWORD})
    assert portal.headers[1]["ar.authToken"] == TOKEN
    ua = portal.headers[0]["user-agent"]
    assert ua == USER_AGENT and ua.startswith("ariston-mcp/") and "Postman" not in ua


async def test_the_session_is_reused(app, portal):
    await app.client.get(MAIN)
    await app.client.get(MAIN)
    assert portal.logins == 1


@pytest.mark.parametrize("status", [401, 405])
async def test_a_refused_session_logs_in_again_once_and_retries(app, portal, status):
    portal.bad_token_status = status
    app.client._token = "stale-token"  # a session the portal no longer accepts
    await app.client.get(MAIN)
    assert [c[1] for c in portal.calls] == [MAIN, "accounts/login", MAIN]
    assert portal.logins == 1


async def test_a_session_refused_again_after_login_is_an_auth_error(app, portal):
    portal.reject_tokens = {TOKEN}
    portal.bad_token_status = 401
    with pytest.raises(AuthError, match="après reconnexion"):
        await app.client.get(MAIN)
    assert portal.logins == 2  # one login, one re-login, no more


async def test_bad_credentials_never_show_the_password(settings, make_app, portal):
    from dataclasses import replace

    app, _ = make_app(replace(settings, password="nope-nope"))
    with pytest.raises(AuthError) as exc:
        await app.client.get(MAIN)
    assert "nope-nope" not in str(exc.value) and USER not in str(exc.value)
    assert len(portal.calls) == 1  # no retry loop on a refused login


async def test_a_429_is_waited_and_retried_even_for_a_write(app, portal, sleeps):
    portal.fail[MODE] = [429, 429]
    await app.client.post(MODE, {"old": 5, "new": 1})
    assert [c[1] for c in portal.writes()] == [MODE] * 3
    assert [s for s in sleeps if s in RATE_LIMIT_DELAYS] == list(RATE_LIMIT_DELAYS[:2])


async def test_a_5xx_on_a_read_is_retried(app, portal, sleeps):
    portal.fail[MAIN] = [503]
    await app.client.get(MAIN)
    assert portal.reads().count(MAIN) == 2


async def test_a_5xx_on_a_write_is_never_retried(app, portal):
    portal.fail[MODE] = [503, 503]
    with pytest.raises(PortalUnavailableError):
        await app.client.post(MODE, {"old": 5, "new": 1})
    assert len(portal.writes()) == 1


async def test_a_network_error_on_a_write_is_never_retried(app, portal):
    portal.transport_errors["/mode"] = 3
    with pytest.raises(PortalUnavailableError):
        await app.client.post(MODE, {"old": 5, "new": 1})
    assert len(portal.writes()) == 1


async def test_a_network_error_on_a_read_is_retried(app, portal):
    portal.transport_errors[MAIN] = 1
    await app.client.get(MAIN)
    assert portal.reads().count(MAIN) == 2


async def test_error_messages_do_not_contain_the_gateway(app, portal):
    portal.fail[MAIN] = [404]
    from mcp_kit.logging_setup import register_secrets

    register_secrets(GATEWAY)
    with pytest.raises(PortalUnavailableError) as exc:
        await app.client.get(MAIN)
    assert GATEWAY not in str(exc.value) and "404" in str(exc.value)


async def test_requests_are_spaced(settings, make_app, portal, sleeps):
    from dataclasses import replace

    app, _ = make_app(replace(settings, min_request_interval_ms=300))
    await app.client.get(MAIN)  # login, then the read: the second waits for the interval
    assert [s for s in sleeps if 0.1 < s <= 0.3]


async def test_unreachable_login_is_unavailable(app, portal):
    portal.transport_errors["accounts/login"] = 1
    with pytest.raises(PortalUnavailableError):
        await app.client.get(MAIN)
