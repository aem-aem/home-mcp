import pytest

from mcp_chat.config import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    ChatConfigError,
    load_settings,
)

ENV = {
    "MCP_URL": "http://127.0.0.1:8000/mcp",
    "LLM_BASE_URL": "https://llm.example/v1",
    "LLM_MODEL": "some-model",
    "LLM_API_KEY": "sk-secret-key-123456",
}


def load(tmp_path, overrides=None, **env):
    return load_settings(overrides, {**ENV, **env}, tmp_path / "none.env")


def test_everything_from_the_environment(tmp_path):
    s = load(tmp_path)
    assert (s.mcp_url, s.llm_base_url, s.llm_model) == (
        "http://127.0.0.1:8000/mcp",
        "https://llm.example/v1",
        "some-model",
    )
    assert (s.approval, s.temperature, s.max_tokens) == (
        "writes",
        DEFAULT_TEMPERATURE,
        DEFAULT_MAX_TOKENS,
    )
    assert s.read_only is False and s.prompt_file is None and s.mcp_token is None
    assert DEFAULT_MAX_TOKENS == 4000  # room for a reply that sums up two devices


def test_command_line_beats_environment_which_beats_the_env_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("LLM_MODEL=from-file\nMCP_URL=http://file/mcp\nLLM_BASE_URL=http://f/v1\n")
    only_file = load_settings(None, {"LLM_API_KEY": "k" * 10}, env_file)
    assert only_file.llm_model == "from-file"
    env_wins = load_settings(None, {"LLM_API_KEY": "k" * 10, "LLM_MODEL": "from-env"}, env_file)
    assert env_wins.llm_model == "from-env"
    cli_wins = load_settings(
        {"model": "from-cli"}, {"LLM_API_KEY": "k" * 10, "LLM_MODEL": "from-env"}, env_file
    )
    assert cli_wins.llm_model == "from-cli"


def test_the_api_key_comes_from_the_environment_or_env_file_only(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("LLM_API_KEY=key-from-file-123\n")
    env = {k: v for k, v in ENV.items() if k != "LLM_API_KEY"}
    assert load_settings(None, env, env_file).llm_api_key == "key-from-file-123"
    # a command-line "api_key" value is ignored: there is no such option
    s = load_settings({"api_key": "from-cli"}, env, env_file)
    assert s.llm_api_key == "key-from-file-123"


@pytest.mark.parametrize(
    "missing,needle",
    [
        ("MCP_URL", "--mcp-url"),
        ("LLM_BASE_URL", "--base-url"),
        ("LLM_MODEL", "--model"),
        ("LLM_API_KEY", "LLM_API_KEY"),
    ],
)
def test_a_missing_setting_is_named_without_leaking_values(tmp_path, missing, needle):
    env = {k: v for k, v in ENV.items() if k != missing}
    with pytest.raises(ChatConfigError) as exc:
        load_settings(None, env, tmp_path / "none.env")
    assert needle in str(exc.value)
    assert "sk-secret-key-123456" not in str(exc.value)


def test_secrets_are_never_in_repr(tmp_path):
    s = load(tmp_path, SOME_TOKEN="tok-secret-value-9999", **{})
    s2 = load_settings(
        {"mcp_token_env": "SOME_TOKEN"},
        {**ENV, "SOME_TOKEN": "tok-secret-value-9999"},
        tmp_path / "x.env",
    )
    for settings in (s, s2):
        text = repr(settings)
        assert "sk-secret-key-123456" not in text and "tok-secret-value-9999" not in text
    assert "tok-secret-value-9999" in s2.secrets and "sk-secret-key-123456" in s2.secrets


def test_the_token_is_read_from_the_variable_whose_name_is_given(tmp_path):
    env = {**ENV, "MCP_TOKEN": "default-token-value", "SALFELD_MCP_TOKEN": "salfeld-token-value"}
    assert load_settings(None, env, tmp_path / "x").mcp_token == "default-token-value"
    s = load_settings({"mcp_token_env": "SALFELD_MCP_TOKEN"}, env, tmp_path / "x")
    assert (s.mcp_token, s.mcp_token_env) == ("salfeld-token-value", "SALFELD_MCP_TOKEN")
    assert load_settings({"mcp_token_env": "ABSENT_VAR"}, env, tmp_path / "x").mcp_token is None


@pytest.mark.parametrize("name", ["A-B", "A B", "A;B", "$(x)"])
def test_the_token_variable_name_must_be_a_plain_name(tmp_path, name):
    with pytest.raises(ChatConfigError, match="mcp-token-env"):
        load(tmp_path, {"mcp_token_env": name})


@pytest.mark.parametrize(
    "overrides,match",
    [
        ({"approval": "yolo"}, "--approval"),
        ({"temperature": "hot"}, "--temperature"),
        ({"temperature": "3"}, "--temperature"),
        ({"max_tokens": "many"}, "--max-tokens"),
        ({"max_tokens": "0"}, "--max-tokens"),
        ({"timezone": "Mars/Base"}, "--timezone"),
        ({"mcp_url": "ftp://x"}, "http"),
        ({"base_url": "llm.example"}, "http"),
    ],
)
def test_invalid_values_are_rejected_with_the_option_named(tmp_path, overrides, match):
    with pytest.raises(ChatConfigError, match=match):
        load(tmp_path, overrides)


def test_options_are_applied(tmp_path):
    s = load(
        tmp_path,
        {
            "approval": "confirm-flag",
            "temperature": "0.7",
            "max_tokens": "250",
            "read_only": True,
            "system_prompt_file": "~/prompt.md",
            "timezone": "Europe/Paris",
        },
    )
    assert (s.approval, s.temperature, s.max_tokens, s.read_only) == (
        "confirm-flag",
        0.7,
        250,
        True,
    )
    assert s.prompt_file.name == "prompt.md" and str(s.timezone) == "Europe/Paris"


def test_variables_can_set_the_optional_settings(tmp_path):
    s = load(
        tmp_path,
        AGENT_APPROVAL="none",
        LLM_TEMPERATURE="1",
        LLM_MAX_TOKENS="64",
        AGENT_PROMPT_FILE="/tmp/p.md",
        AGENT_TIMEZONE="UTC",
    )
    assert (s.approval, s.temperature, s.max_tokens) == ("none", 1.0, 64)
    assert str(s.prompt_file) == "/tmp/p.md"


def test_an_empty_token_variable_name_falls_back_to_the_default(tmp_path):
    s = load_settings(
        {"mcp_token_env": ""}, {**ENV, "MCP_TOKEN": "default-token-value"}, tmp_path / "x"
    )
    assert s.mcp_token_env == "MCP_TOKEN" and s.mcp_token == "default-token-value"
