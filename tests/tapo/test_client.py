import pytest

from tapo_mcp import endpoints
from tapo_mcp.client import RATE_LIMIT_DELAYS, USER_AGENT, check_cloud_url
from tapo_mcp.errors import (
    AuthError,
    CloudError,
    DeviceOfflineError,
    MfaRequiredError,
    PortalUnavailableError,
)

from .fakes import DEVICE_ID, ENTRY, NEW_TOKEN, PASSWORD, REGIONAL, TOKEN, USER


def passthrough_calls(cloud):
    return sum(1 for _, path, _ in cloud.calls if path == endpoints.PASSTHROUGH)


async def read(app, method=endpoints.GET_DEVICE_INFO):
    return await app.client.passthrough(DEVICE_ID, method, write=False)


# --- login -------------------------------------------------------------------------------------


async def test_login_goes_through_the_entry_host_then_the_regional_one(app, cloud):
    await read(app)
    assert [(h, p) for h, p, _ in cloud.calls[:3]] == [
        (ENTRY, endpoints.ACCOUNT_STATUS),
        (REGIONAL, endpoints.LOGIN),
        (REGIONAL, endpoints.PASSTHROUGH),
    ]
    login_body = cloud.calls[1][2]
    assert login_body["cloudUserName"] == USER and login_body["cloudPassword"] == PASSWORD
    assert login_body["appType"] == endpoints.APP_TYPE and login_body["platform"] == "Android"


async def test_every_request_is_signed_and_the_token_only_goes_after_login(app, cloud):
    await read(app)
    assert all(cloud.signature_checks)
    assert "token" not in cloud.params[0] and "token" not in cloud.params[1]
    assert cloud.params[2]["token"] == TOKEN
    assert cloud.params[2]["appName"] == endpoints.APP_TYPE and "termID" in cloud.params[2]


async def test_the_user_agent_is_honest(app, cloud):
    await read(app)
    ua = cloud.headers[0]["user-agent"]
    assert ua == USER_AGENT and ua.startswith("tapo-mcp/") and "Dalvik" not in ua


async def test_the_session_is_reused(app, cloud):
    await read(app)
    await read(app, endpoints.GET_COUNTDOWN)
    assert cloud.logins == 1
    assert [p for _, p, _ in cloud.calls].count(endpoints.LOGIN) == 1


async def test_the_answer_of_the_plug_is_unwrapped(app, cloud):
    cloud.on = True
    result = await read(app)
    assert result["device_on"] is True


# --- login failures never loop -----------------------------------------------------------------


async def test_wrong_credentials_stop_at_one_attempt_and_show_no_secret(settings, make_app, cloud):
    from dataclasses import replace

    app, _ = make_app(replace(settings, password="nope-nope-nope"))
    with pytest.raises(AuthError) as exc:
        await read(app)
    assert "nope-nope-nope" not in str(exc.value) and USER not in str(exc.value)
    assert [p for _, p, _ in cloud.calls].count(endpoints.LOGIN) == 1


async def test_a_locked_account_is_reported_and_not_retried(app, cloud):
    cloud.login_error = endpoints.ACCOUNT_LOCKED
    with pytest.raises(AuthError, match="verrouillé"):
        await read(app)
    assert [p for _, p, _ in cloud.calls].count(endpoints.LOGIN) == 1


async def test_a_verification_code_request_is_explained(app, cloud):
    cloud.login_error = endpoints.MFA_REQUIRED
    with pytest.raises(MfaRequiredError, match="vérification par e-mail"):
        await read(app)


@pytest.mark.parametrize("inner", [-20601, "-20601", "-20675", -20677])
async def test_a_failure_hidden_inside_a_successful_answer_is_seen(app, cloud, inner):
    cloud.login_inner_error = inner
    with pytest.raises(AuthError):
        await read(app)


# --- token renewal -----------------------------------------------------------------------------


async def test_an_expired_token_is_renewed_once_and_the_call_retried(app, cloud):
    await read(app)
    cloud.expire_token_once = True
    result = await read(app)
    assert result["device_on"] is False
    assert cloud.refreshes == 1 and cloud.logins == 1
    assert cloud.params[-1]["token"] == NEW_TOKEN


async def test_an_expired_refresh_token_means_one_new_login(app, cloud):
    await read(app)
    cloud.expire_token_once = True
    cloud.refresh_fails = True
    await read(app)
    assert cloud.refreshes == 1 and cloud.logins == 2


async def test_a_token_refused_again_after_renewal_is_an_error_not_a_loop(app, cloud):
    await read(app)
    cloud.token = "something-else"  # the cloud now refuses every token we can get
    original_login = cloud._login

    def login_with_bad_token(body):
        response = original_login(body)
        cloud.token = "something-else-again"
        return response

    cloud._login = login_with_bad_token
    cloud.refresh_fails = True
    with pytest.raises(AuthError, match="après renouvellement"):
        await read(app)


# --- addresses ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://eu-wap.tplinkcloud.com",
        "https://evil.example",
        "https://tplinkcloud.com.evil.example",
    ],
)
def test_only_https_addresses_on_the_cloud_domain_are_accepted(url):
    with pytest.raises(PortalUnavailableError):
        check_cloud_url(url)


@pytest.mark.parametrize("url", [ENTRY, REGIONAL, "https://n-euw1-wap.tplinkcloud.com/"])
def test_cloud_addresses_are_accepted(url):
    assert check_cloud_url(url) == url.rstrip("/")


async def test_a_regional_address_outside_the_cloud_domain_receives_nothing(app, cloud):
    cloud.regional = "https://evil.example"
    with pytest.raises(PortalUnavailableError):
        await read(app)
    assert [h for h, _, _ in cloud.calls] == [ENTRY]  # the password never left for the other host


# --- plug and cloud errors ---------------------------------------------------------------------


async def test_an_offline_plug_is_its_own_error(app, cloud):
    cloud.online = False
    with pytest.raises(DeviceOfflineError, match="hors ligne"):
        await read(app)


async def test_an_error_of_the_plug_is_read_even_when_the_cloud_says_ok(app, cloud):
    cloud.device_error[endpoints.SET_DEVICE_INFO] = -1008
    with pytest.raises(CloudError) as exc:
        await app.client.passthrough(
            DEVICE_ID, endpoints.SET_DEVICE_INFO, {"device_on": True}, write=True
        )
    assert exc.value.code == -1008 and endpoints.SET_DEVICE_INFO in str(exc.value)


async def test_an_error_of_the_cloud_names_the_method_and_the_code(app, cloud):
    cloud.cloud_error[endpoints.GET_COUNTDOWN] = -20104
    with pytest.raises(CloudError, match=endpoints.GET_COUNTDOWN) as exc:
        await read(app, endpoints.GET_COUNTDOWN)
    assert exc.value.code == -20104


# --- retries -----------------------------------------------------------------------------------


async def test_a_5xx_on_a_read_is_retried(app, cloud):
    cloud.fail_http[endpoints.GET_DEVICE_INFO] = [503]
    await read(app)
    assert passthrough_calls(cloud) == 2


async def test_a_5xx_on_a_write_is_never_retried(app, cloud):
    cloud.fail_http[endpoints.SET_DEVICE_INFO] = [503, 503]
    with pytest.raises(PortalUnavailableError):
        await app.client.passthrough(
            DEVICE_ID, endpoints.SET_DEVICE_INFO, {"device_on": True}, write=True
        )
    assert passthrough_calls(cloud) == 1


async def test_a_network_error_on_a_write_is_never_retried(app, cloud):
    cloud.net_errors[endpoints.SET_DEVICE_INFO] = 3
    with pytest.raises(PortalUnavailableError):
        await app.client.passthrough(
            DEVICE_ID, endpoints.SET_DEVICE_INFO, {"device_on": True}, write=True
        )
    assert cloud.net_errors[endpoints.SET_DEVICE_INFO] == 2  # one attempt only


async def test_a_network_error_on_a_read_is_retried(app, cloud):
    cloud.net_errors[endpoints.GET_DEVICE_INFO] = 1
    await read(app)
    assert cloud.net_errors[endpoints.GET_DEVICE_INFO] == 0


async def test_a_429_is_waited_and_retried_even_for_a_write(app, cloud, sleeps):
    cloud.fail_http[endpoints.SET_DEVICE_INFO] = [429, 429]
    await app.client.passthrough(
        DEVICE_ID, endpoints.SET_DEVICE_INFO, {"device_on": True}, write=True
    )
    assert cloud.on is True
    assert [s for s in sleeps if s in RATE_LIMIT_DELAYS] == list(RATE_LIMIT_DELAYS[:2])


async def test_an_unreachable_cloud_is_reported_without_secrets(app, cloud):
    cloud.net_errors[endpoints.ACCOUNT_STATUS] = 5
    with pytest.raises(PortalUnavailableError) as exc:
        await read(app)
    assert (
        USER not in str(exc.value)
        and PASSWORD not in str(exc.value)
        and TOKEN not in str(exc.value)
    )
