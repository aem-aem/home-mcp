import pytest

pytest.importorskip("strands", reason="install the agent extra: uv sync --extra agent")


@pytest.fixture(autouse=True)
def clean_agent_environment(monkeypatch):
    """Every mcp_chat test starts from a known environment, with a dummy LLM key."""
    for key in (
        "MCP_URL",
        "LLM_BASE_URL",
        "LLM_MODEL",
        "AGENT_APPROVAL",
        "AGENT_PROMPT_FILE",
        "AGENT_TIMEZONE",
        "MCP_TOKEN",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("LLM_API_KEY", "llm-key-for-tests-123")
