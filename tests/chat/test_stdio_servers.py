"""mcp-chat can start MCP servers itself and speak to them on stdin/stdout (no port, no URL)."""

import importlib
import os
import re
import sys
import time
from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from mcp_chat.config import ChatSettings, McpServer, load_settings
from mcp_chat.core import ChatAgent

from .support import RunningDemo, ScriptedModel, call, say

PARIS = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 12, 9, 20, 0, tzinfo=PARIS)
ENV = {"LLM_API_KEY": "sk-secret-key-123456", "LLM_BASE_URL": "http://l/v1", "LLM_MODEL": "m"}
DEMO = (sys.executable, "-m", "tests.chat.stdio_demo")
OTHER = (*DEMO, "--other")


def config_error():
    """Looked up when needed: another test reloads `mcp_chat.config`, which replaces the class."""
    return importlib.import_module("mcp_chat.config").ChatConfigError


def chat_error():
    return importlib.import_module("mcp_chat.errors").ChatError


def load(tmp_path, overrides=None, env=None):
    return load_settings(overrides, {**ENV, **(env or {})}, tmp_path / "none.env")


def settings_for(*servers, **changes):
    base = ChatSettings(
        mcp_url="",
        extra_mcp_servers=tuple(servers),
        llm_base_url="http://llm.test/v1",
        llm_model="test-model",
        llm_api_key="llm-key-not-used",
        timezone=PARIS,
    )
    return replace(base, **changes)


def agent_with(settings, script):
    model = ScriptedModel(script)
    return ChatAgent(settings, model=model, now=lambda: NOW), model


# --- configuration -----------------------------------------------------------------------------


def test_a_command_is_a_server_and_needs_no_url(tmp_path):
    s = load(tmp_path, {"mcp_command": ["salfeld-mcp"]})
    assert s.mcp_url == "" and [m.command for m in s.servers] == [("salfeld-mcp",)]
    assert s.servers[0].label == "salfeld-mcp (stdio)" and s.servers[0].name is None


def test_arguments_quotes_and_a_name_are_understood(tmp_path):
    s = load(
        tmp_path,
        {"mcp_command": ["tapo=/opt/my tools/tapo-mcp --trace", "ariston-mcp --foo 'a b'"]},
    )
    assert [(m.name, m.command) for m in s.servers] == [
        ("tapo", ("/opt/my", "tools/tapo-mcp", "--trace")),
        (None, ("ariston-mcp", "--foo", "a b")),
    ]


def test_quoted_paths_with_spaces_survive(tmp_path):
    s = load(tmp_path, {"mcp_command": ["tapo='/opt/my tools/tapo-mcp'"]})
    assert s.servers[0].command == ("/opt/my tools/tapo-mcp",)


def test_urls_and_commands_can_be_mixed_with_the_url_first(tmp_path):
    s = load(tmp_path, {"mcp_url": ["http://a/mcp"], "mcp_command": ["b-mcp"]})
    assert [m.label for m in s.servers] == ["http://a/mcp", "b-mcp (stdio)"]
    assert s.mcp_url == "http://a/mcp"


def test_a_command_on_the_command_line_replaces_the_mcp_url_of_the_environment(tmp_path):
    s = load(tmp_path, {"mcp_command": ["b-mcp"]}, {"MCP_URL": "http://127.0.0.1:8000/mcp"})
    assert s.mcp_url == "" and [m.label for m in s.servers] == ["b-mcp (stdio)"]


def test_without_a_command_the_environment_url_still_applies(tmp_path):
    s = load(tmp_path, env={"MCP_URL": "http://127.0.0.1:8000/mcp"})
    assert [m.label for m in s.servers] == ["http://127.0.0.1:8000/mcp"]


def test_urls_and_commands_given_together_on_the_command_line_are_both_kept(tmp_path):
    s = load(
        tmp_path,
        {"mcp_url": ["http://a/mcp"], "mcp_command": ["b-mcp"]},
        {"MCP_URL": "http://z/mcp"},
    )
    assert [m.label for m in s.servers] == ["http://a/mcp", "b-mcp (stdio)"]


def test_no_server_at_all_names_both_ways_to_give_one(tmp_path):
    with pytest.raises(config_error(), match="--mcp-url.*--mcp-command"):
        load(tmp_path)


@pytest.mark.parametrize("bad", ["", "   ", "'unclosed"])
def test_a_bad_command_is_refused(tmp_path, bad):
    with pytest.raises(config_error(), match="mcp-command"):
        load(tmp_path, {"mcp_command": [bad]})


def test_the_log_file_setting(tmp_path):
    assert load(tmp_path, {"mcp_command": ["x"], "mcp_log": "/tmp/s.log"}).mcp_log == "/tmp/s.log"
    assert load(tmp_path, {"mcp_command": ["x"]}).mcp_log is None


# --- real subprocesses ----------------------------------------------------------------------


async def test_a_stdio_server_is_started_used_and_stopped(tmp_path):
    log = tmp_path / "servers.log"
    settings = settings_for(McpServer(command=DEMO), mcp_log=str(log))
    agent, _ = agent_with(settings, [call("read_thing", name="abc"), say("c'est fait")])
    async with agent:
        assert agent.tool_names == ["plain_write", "read_thing", "unannotated", "write_thing"]
        turn = await agent.ask("lis abc")
        results = str(agent._agent.messages)
    assert turn.text == "c'est fait" and "value of abc" in results  # the tool ran in the child
    pid = int(re.search(r"pid=(\d+)", log.read_text()).group(1))
    for _ in range(50):  # the child exits with the agent
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        pytest.fail("the stdio server is still running after the agent closed")


async def test_what_the_server_prints_goes_to_the_file_and_the_file_is_private(tmp_path, capfd):
    log = tmp_path / "servers.log"
    agent, _ = agent_with(settings_for(McpServer(command=DEMO), mcp_log=str(log)), [])
    async with agent:
        pass
    assert "demo stdio server started" in log.read_text()
    assert "demo stdio server started" not in capfd.readouterr().err  # not in the terminal
    assert (log.stat().st_mode & 0o777) == 0o600


async def test_without_a_log_file_the_messages_stay_on_stderr(capfd):
    agent, _ = agent_with(settings_for(McpServer(command=DEMO)), [])
    async with agent:
        pass
    assert "demo stdio server started" in capfd.readouterr().err


async def test_the_servers_start_at_the_same_time(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_STARTUP_DELAY", "1.5")
    settings = settings_for(McpServer(command=DEMO), McpServer(command=OTHER, name="o"))
    agent, _ = agent_with(replace(settings, mcp_log=str(tmp_path / "s.log")), [])
    started = time.monotonic()
    async with agent:
        elapsed = time.monotonic() - started
        assert "read_other" in agent.tool_names and "read_thing" in agent.tool_names
    assert elapsed < 3.0  # two servers of 1.5 s each, one after the other, would take 3 s or more


async def test_the_agents_environment_reaches_the_server(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_STARTUP_DELAY", "0.2")  # only reaches the child if the env is passed
    monkeypatch.setenv("SOME_SETTING_OF_THE_SERVER", "present")
    agent, _ = agent_with(
        settings_for(McpServer(command=DEMO), mcp_log=str(tmp_path / "s.log")), []
    )
    started = time.monotonic()
    async with agent:
        pass
    assert time.monotonic() - started >= 0.2


async def test_a_command_that_does_not_exist_is_reported_by_name(tmp_path):
    settings = settings_for(
        McpServer(command=("/nonexistent/tapo-mcp",)), mcp_log=str(tmp_path / "s.log")
    )
    agent, _ = agent_with(settings, [])
    with pytest.raises(chat_error()) as exc:
        await agent.start()
    assert "tapo-mcp (stdio)" in str(exc.value) and "injoignable" in str(exc.value)


async def test_one_failing_server_stops_the_others(tmp_path):
    log = tmp_path / "s.log"
    settings = settings_for(
        McpServer(command=DEMO), McpServer(command=("/nonexistent/x",)), mcp_log=str(log)
    )
    agent, _ = agent_with(settings, [])
    with pytest.raises(chat_error()):
        await agent.start()
    pid = int(re.search(r"pid=(\d+)", log.read_text()).group(1))
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    pytest.fail("the server that did start is still running")


async def test_http_and_stdio_servers_work_together(tmp_path):
    async with RunningDemo() as http:
        settings = settings_for(
            McpServer(command=OTHER, name="o"),
            mcp_log=str(tmp_path / "s.log"),
        )
        settings = replace(settings, mcp_url=http.url)
        agent, _ = agent_with(
            settings, [call("read_thing", name="h"), call("read_other", name="s"), say("fini")]
        )
        async with agent:
            assert "read_thing" in agent.tool_names and "read_other" in agent.tool_names
            turn = await agent.ask("les deux")
            results = str(agent._agent.messages)
    assert turn.text == "fini" and http.calls == [("read_thing", "h")]
    assert "other value of s" in results


async def test_approvals_cover_the_tools_of_a_stdio_server(tmp_path):
    agent, _ = agent_with(
        settings_for(McpServer(command=DEMO), mcp_log=str(tmp_path / "s.log")),
        [call("plain_write", x=1)],
    )
    async with agent:
        turn = await agent.ask("écris")
    [approval] = turn.approvals
    assert approval.tool == "plain_write"


async def test_the_model_is_built_while_the_servers_start(tmp_path, monkeypatch):
    """The client library of the LLM is slow to import: it must not wait for the servers."""
    import mcp_chat.core as core

    monkeypatch.setenv("DEMO_STARTUP_DELAY", "1.2")

    def slow_build_model(settings):
        time.sleep(1.2)
        return ScriptedModel([])

    monkeypatch.setattr(core, "build_model", slow_build_model)
    settings = settings_for(McpServer(command=DEMO), mcp_log=str(tmp_path / "s.log"))
    agent = core.ChatAgent(settings, now=lambda: NOW)  # no model given: it is built at start
    started = time.monotonic()
    async with agent:
        elapsed = time.monotonic() - started
    # The server alone takes about 2.2 s (1.2 s of delay plus its own boot); built one after the
    # other with the 1.2 s model it would take 3.4 s or more.
    assert elapsed < 2.9


async def test_a_model_that_cannot_be_built_stops_the_servers(tmp_path, monkeypatch):
    import mcp_chat.core as core

    log = tmp_path / "s.log"

    def broken(settings):
        raise RuntimeError("bad llm settings")

    monkeypatch.setattr(core, "build_model", broken)
    agent = core.ChatAgent(settings_for(McpServer(command=DEMO), mcp_log=str(log)), now=lambda: NOW)
    with pytest.raises(RuntimeError, match="bad llm settings"):
        await agent.start()
    pid = int(re.search(r"pid=(\d+)", log.read_text()).group(1))
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    pytest.fail("the server is still running")
