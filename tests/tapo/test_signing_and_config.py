import base64
import hashlib
import hmac

import pytest

from tapo_mcp import endpoints
from tapo_mcp.config import load_settings
from tapo_mcp.errors import ConfigError
from tapo_mcp.signing import content_md5, signing_headers

from .fakes import ENTRY, PASSWORD, USER

ENV = {"TAPO_USER": USER, "TAPO_PASSWORD": PASSWORD}


def load(tmp_path, **extra):
    return load_settings({**ENV, **extra}, env_file=tmp_path / "none.env")


# --- signing -----------------------------------------------------------------------------------


def test_the_signature_is_the_documented_hmac_sha1():
    body = b'{"method": "getDeviceList"}'
    headers = signing_headers(
        body, "/", access_key="AK", secret_key="SK", timestamp="9999999999", nonce="nonce-1"
    )
    md5 = base64.b64encode(hashlib.md5(body).digest()).decode()
    expected = hmac.new(b"SK", f"{md5}\n9999999999\nnonce-1\n/".encode(), hashlib.sha1).hexdigest()
    assert headers["Content-MD5"] == md5 == content_md5(body)
    assert headers["X-Authorization"] == (
        f"Timestamp=9999999999, Nonce=nonce-1, AccessKey=AK, Signature={expected}"
    )


def test_every_request_gets_a_fresh_nonce():
    a = signing_headers(b"{}", "/", access_key="a", secret_key="s", timestamp="1")
    b = signing_headers(b"{}", "/", access_key="a", secret_key="s", timestamp="1")
    assert a["X-Authorization"] != b["X-Authorization"]


def test_the_path_is_part_of_what_is_signed():
    a = signing_headers(b"{}", "/a", access_key="a", secret_key="s", timestamp="1", nonce="n")
    b = signing_headers(b"{}", "/b", access_key="a", secret_key="s", timestamp="1", nonce="n")
    assert a["X-Authorization"] != b["X-Authorization"]


# --- configuration -----------------------------------------------------------------------------


@pytest.mark.parametrize("missing", ["TAPO_USER", "TAPO_PASSWORD"])
def test_a_missing_credential_is_named_and_no_value_is_shown(tmp_path, missing):
    env = {k: v for k, v in ENV.items() if k != missing}
    with pytest.raises(ConfigError) as exc:
        load_settings(env, env_file=tmp_path / "none.env")
    assert missing in str(exc.value) and all(v not in str(exc.value) for v in env.values())


def test_defaults(tmp_path):
    s = load(tmp_path)
    assert (s.transport, s.host, s.port, s.mcp_token) == ("stdio", "127.0.0.1", 8000, None)
    assert s.device is None and s.read_only is False and s.entry_url == endpoints.ENTRY_URL


def test_secrets_are_masked_and_never_in_repr(tmp_path):
    token = "a-long-enough-secret-token"
    s = load(tmp_path, TAPO_MCP_TOKEN=token)
    assert set(s.secrets) == {USER, PASSWORD, token}
    assert not any(secret in repr(s) for secret in s.secrets)


def test_device_timezone_and_read_only_come_from_the_environment(tmp_path):
    s = load(
        tmp_path, TAPO_DEVICE=" Prise salon ", TAPO_TIMEZONE="Europe/Paris", TAPO_READ_ONLY="1"
    )
    assert s.device == "Prise salon" and s.read_only is True and str(s.timezone) == "Europe/Paris"
    assert load(tmp_path, TAPO_BASE_URL=ENTRY + "/").entry_url == ENTRY


@pytest.mark.parametrize(
    "key,value",
    [
        ("TAPO_MCP_TRANSPORT", "websocket"),
        ("TAPO_MCP_TOKEN", "short"),
        ("TAPO_TRACE_API", "everything"),
        ("TAPO_TIMEZONE", "Mars/Olympus"),
        ("TAPO_READ_ONLY", "maybe"),
    ],
)
def test_invalid_options_name_the_variable(tmp_path, key, value):
    with pytest.raises(ConfigError, match=key):
        load(tmp_path, **{key: value})
