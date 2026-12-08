import pytest

from ariston_mcp.config import load_settings
from ariston_mcp.errors import ConfigError

from .fakes import GATEWAY, PASSWORD, USER

ENV = {"ARISTON_USER": USER, "ARISTON_PASSWORD": PASSWORD}


def load(tmp_path, **extra):
    return load_settings({**ENV, **extra}, env_file=tmp_path / "none.env")


@pytest.mark.parametrize("missing", ["ARISTON_USER", "ARISTON_PASSWORD"])
def test_a_missing_credential_is_named_and_no_value_is_shown(tmp_path, missing):
    env = {k: v for k, v in ENV.items() if k != missing}
    with pytest.raises(ConfigError) as exc:
        load_settings(env, env_file=tmp_path / "none.env")
    assert missing in str(exc.value)
    assert all(v not in str(exc.value) for v in env.values())


def test_defaults(tmp_path):
    s = load(tmp_path)
    assert (s.transport, s.host, s.port, s.mcp_token) == ("stdio", "127.0.0.1", 8000, None)
    assert s.gateway_id is None and s.read_only is False and s.trace_api == "off"
    assert s.base_url.startswith("https://www.ariston-net.remotethermo.com/")


def test_secrets_are_masked_and_never_in_repr(tmp_path):
    token = "a-long-enough-secret-token"
    s = load(tmp_path, ARISTON_GATEWAY_ID=GATEWAY, ARISTON_MCP_TOKEN=token)
    assert set(s.secrets) == {USER, PASSWORD, GATEWAY, token}
    shown = repr(s)
    assert not any(secret in shown for secret in s.secrets)


def test_the_env_file_is_read_and_the_environment_wins(tmp_path):
    f = tmp_path / ".env"
    f.write_text(
        f"ARISTON_USER=from-file\nARISTON_PASSWORD={PASSWORD}\nARISTON_GATEWAY_ID=FILEGW\n"
    )
    s = load_settings({"ARISTON_USER": "from-env"}, env_file=f)
    assert (s.user, s.gateway_id) == ("from-env", "FILEGW")


@pytest.mark.parametrize(
    "key,value",
    [
        ("ARISTON_MCP_TRANSPORT", "websocket"),
        ("ARISTON_MCP_PORT", "0"),
        ("ARISTON_MCP_TOKEN", "short"),
        ("ARISTON_TRACE_API", "everything"),
        ("ARISTON_LOG_LEVEL", "LOUD"),
        ("ARISTON_READ_ONLY", "maybe"),
    ],
)
def test_invalid_options_name_the_variable(tmp_path, key, value):
    with pytest.raises(ConfigError, match=key):
        load(tmp_path, **{key: value})


def test_read_only_and_trace_come_from_the_environment(tmp_path):
    s = load(tmp_path, ARISTON_READ_ONLY="true", ARISTON_TRACE_API="bodies")
    assert s.read_only is True and s.trace_api == "bodies"
