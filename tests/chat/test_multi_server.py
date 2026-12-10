"""mcp-chat can use several MCP servers at once, each with its own token."""

from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from mcp_chat.config import ChatConfigError, ChatSettings, McpServer, load_settings
from mcp_chat.core import ChatAgent, ChatError

from .support import RunningDemo, ScriptedModel, build_other_server, build_overlap_server, call, say

PARIS = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 12, 4, 7, 15, tzinfo=PARIS)
TOKEN_A = "token-of-server-a-0123456789"
TOKEN_B = "token-of-server-b-0123456789"
ENV = {"LLM_API_KEY": "sk-secret-key-123456", "LLM_BASE_URL": "http://l/v1", "LLM_MODEL": "m"}


def load(tmp_path, overrides=None, env=None):
    return load_settings(overrides, {**ENV, **(env or {})}, tmp_path / "none.env")


# --- configuration --------------------------------------------------------------------------


def test_one_url_is_one_server_as_before(tmp_path):
    s = load(tmp_path, {"mcp_url": "http://a/mcp"}, {"MCP_TOKEN": TOKEN_A})
    assert [m.url for m in s.servers] == ["http://a/mcp"]
    assert (s.mcp_url, s.mcp_token, s.extra_mcp_servers) == ("http://a/mcp", TOKEN_A, ())


def test_repeated_urls_each_get_their_own_token_variable(tmp_path):
    s = load(
        tmp_path,
        {"mcp_url": ["http://a/mcp,TOKEN_A", "http://b/mcp,TOKEN_B", "http://c/mcp"]},
        {"TOKEN_A": TOKEN_A, "TOKEN_B": TOKEN_B, "MCP_TOKEN": "default-token-value"},
    )
    assert [(m.url, m.token_env, m.token) for m in s.servers] == [
        ("http://a/mcp", "TOKEN_A", TOKEN_A),
        ("http://b/mcp", "TOKEN_B", TOKEN_B),
        ("http://c/mcp", "MCP_TOKEN", "default-token-value"),
    ]
    assert s.mcp_url == "http://a/mcp" and s.mcp_token == TOKEN_A


def test_the_token_env_option_is_the_default_of_servers_without_their_own(tmp_path):
    s = load(
        tmp_path,
        {"mcp_url": ["http://a/mcp", "http://b/mcp,OTHER"], "mcp_token_env": "SHARED"},
        {"SHARED": "shared-token-value", "OTHER": "other-token-value"},
    )
    assert [m.token for m in s.servers] == ["shared-token-value", "other-token-value"]


def test_the_env_variable_lists_servers_separated_by_spaces(tmp_path):
    s = load(tmp_path, env={"MCP_URL": "http://a/mcp,TOKEN_A  http://b/mcp", "TOKEN_A": TOKEN_A})
    assert [m.url for m in s.servers] == ["http://a/mcp", "http://b/mcp"]
    assert s.servers[0].token == TOKEN_A and s.servers[1].token is None


def test_every_token_is_a_secret_and_none_is_in_the_repr(tmp_path):
    s = load(
        tmp_path,
        {"mcp_url": ["http://a/mcp,TOKEN_A", "http://b/mcp,TOKEN_B"]},
        {"TOKEN_A": TOKEN_A, "TOKEN_B": TOKEN_B},
    )
    assert {TOKEN_A, TOKEN_B, "sk-secret-key-123456"} <= set(s.secrets)
    assert TOKEN_A not in repr(s) and TOKEN_B not in repr(s)


def test_a_name_in_front_of_the_url_names_the_server(tmp_path):
    s = load(
        tmp_path,
        {"mcp_url": ["http://a/mcp", "tapo=http://b/mcp,TOKEN_B"]},
        {"TOKEN_B": TOKEN_B},
    )
    assert [(m.url, m.name, m.token) for m in s.servers] == [
        ("http://a/mcp", None, None),
        ("http://b/mcp", "tapo", TOKEN_B),
    ]
    first = load(tmp_path, {"mcp_url": ["a=http://a/mcp"]})
    assert first.mcp_name == "a" and first.servers[0].name == "a"


@pytest.mark.parametrize(
    "urls,match",
    [
        (["http://a/mcp", "ftp://b/mcp"], "http"),
        (["http://a/mcp,bad-name"], "variable"),
        ([" "], "manquante"),
    ],
)
def test_bad_server_entries_are_refused(tmp_path, urls, match):
    with pytest.raises(ChatConfigError, match=match):
        load(tmp_path, {"mcp_url": urls})


# --- real servers ---------------------------------------------------------------------------


def settings_for(*demos_and_tokens, **changes):
    (first_demo, first_token), *rest = demos_and_tokens
    base = ChatSettings(
        mcp_url=first_demo.url,
        mcp_token=first_token,
        extra_mcp_servers=tuple(McpServer(d.url, "TOKEN", t) for d, t in rest),
        llm_base_url="http://llm.test/v1",
        llm_model="test-model",
        llm_api_key="llm-key-not-used",
        timezone=PARIS,
    )
    return replace(base, **changes)


def agent_with(settings, script):
    model = ScriptedModel(script)
    return ChatAgent(settings, model=model, now=lambda: NOW), model


async def test_the_tools_of_both_servers_are_offered_and_calls_reach_the_right_one():
    async with (
        RunningDemo(token=TOKEN_A) as a,
        RunningDemo(token=TOKEN_B, build=build_other_server) as b,
    ):
        settings = settings_for((a, TOKEN_A), (b, TOKEN_B))
        agent, model = agent_with(
            settings, [call("read_other", name="x"), call("read_thing", name="y"), say("fini")]
        )
        async with agent:
            assert agent.tool_names == [
                "plain_write",
                "read_other",
                "read_thing",
                "unannotated",
                "write_other",
                "write_thing",
            ]
            turn = await agent.ask("lis les deux")
    assert turn.text == "fini"
    assert a.calls == [("read_thing", "y")] and b.calls == [("read_other", "x")]
    assert "write_other" in model.seen[0]["tools"] and "read_thing" in model.seen[0]["tools"]


async def test_the_approval_policy_covers_the_tools_of_every_server():
    async with RunningDemo() as a, RunningDemo(build=build_other_server) as b:
        agent, _ = agent_with(settings_for((a, None), (b, None)), [call("write_other", value=3)])
        async with agent:
            turn = await agent.ask("écris")
    [approval] = turn.approvals
    assert approval.tool == "write_other" and b.calls == [] and a.calls == []


async def test_confirm_flag_lets_the_preview_of_the_second_server_through():
    async with RunningDemo() as a, RunningDemo(build=build_other_server) as b:
        settings = settings_for((a, None), (b, None), approval="confirm-flag")
        agent, _ = agent_with(
            settings, [call("write_other", value=3), call("write_other", value=3, confirm=True)]
        )
        async with agent:
            turn = await agent.ask("écris")
    assert turn.needs_approval  # only the confirm=true call waits for a yes
    assert [x.arguments for x in turn.approvals] == [{"value": 3, "confirm": True}]
    assert b.calls == []


async def test_read_only_drops_the_write_tools_of_every_server():
    async with RunningDemo() as a, RunningDemo(build=build_other_server) as b:
        agent, _ = agent_with(settings_for((a, None), (b, None), read_only=True), [])
        async with agent:
            assert agent.tool_names == ["read_other", "read_thing"]


async def test_a_wrong_token_on_the_second_server_names_only_that_server():
    async with RunningDemo() as a, RunningDemo(token=TOKEN_B, build=build_other_server) as b:
        agent, _ = agent_with(settings_for((a, None), (b, "wrong-token-wrong-token")), [])
        with pytest.raises(ChatError) as exc:
            await agent.start()
    message = str(exc.value)
    assert b.url in message and a.url not in message and "wrong-token" not in message


async def test_two_servers_with_the_same_tool_name_are_refused_clearly():
    async with RunningDemo() as a, RunningDemo() as b:
        agent, _ = agent_with(settings_for((a, None), (b, None)), [])
        with pytest.raises(ChatError) as exc:
            await agent.start()
    message = str(exc.value)
    assert "read_thing" in message and a.url in message and b.url in message
    assert "NOM=URL" in message  # and it says how to solve it


def named(settings, *names):
    """The same settings with a name on the first server and on each of the others."""
    first, *others = names
    return replace(
        settings,
        mcp_name=first,
        extra_mcp_servers=tuple(
            replace(m, name=n) for m, n in zip(settings.extra_mcp_servers, others, strict=True)
        ),
    )


async def test_named_servers_with_the_same_tool_names_get_their_name_in_front():
    async with RunningDemo() as a, RunningDemo() as b:
        settings = named(settings_for((a, None), (b, None)), "a_mcp", "b_mcp")
        agent, _ = agent_with(
            settings,
            [call("b_mcp_read_thing", name="x"), call("a_mcp_read_thing", name="y"), say("ok")],
        )
        async with agent:
            names = agent.tool_names
            assert "a_mcp_read_thing" in names and "b_mcp_read_thing" in names
            assert "read_thing" not in names  # the bare name would be ambiguous
            turn = await agent.ask("lis les deux")
    assert turn.text == "ok"
    assert a.calls == [("read_thing", "y")] and b.calls == [("read_thing", "x")]  # each its own


async def test_only_the_tools_in_conflict_are_renamed():
    async with RunningDemo() as a, RunningDemo(build=build_other_server) as b:
        # `read_thing`... and `read_other`... have different names: nothing to rename
        settings = named(settings_for((a, None), (b, None)), "a_mcp", "b_mcp")
        agent, _ = agent_with(settings, [])
        async with agent:
            assert agent.tool_names == [
                "plain_write",
                "read_other",
                "read_thing",
                "unannotated",
                "write_other",
                "write_thing",
            ]


async def test_a_server_keeps_the_names_of_its_tools_that_are_not_in_conflict():
    async with RunningDemo() as a, RunningDemo(build=build_overlap_server) as c:
        settings = named(settings_for((a, None), (c, None)), "a_mcp", "c_mcp")
        agent, _ = agent_with(
            settings, [call("read_extra", name="e"), call("c_mcp_read_thing", name="c"), say("ok")]
        )
        async with agent:
            names = agent.tool_names
            assert {"a_mcp_read_thing", "c_mcp_read_thing", "read_extra"} <= set(names)
            assert "plain_write" in names and "read_thing" not in names
            await agent.ask("go")
    assert c.calls == [("read_extra", "e"), ("read_thing", "c")]


async def test_two_servers_with_the_same_name_are_refused(tmp_path):
    with pytest.raises(ChatConfigError, match="même nom"):
        load(tmp_path, {"mcp_url": ["x=http://a/mcp", "x=http://b/mcp"]})
