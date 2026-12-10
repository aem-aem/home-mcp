"""`{{tool:name}}` in a prompt: the tool by the name it has in this session."""

from datetime import datetime
from zoneinfo import ZoneInfo

from mcp_chat.config import ChatSettings, McpServer
from mcp_chat.core import ChatAgent
from mcp_chat.prompt import render_prompt

from .support import RunningDemo, ScriptedModel, build_overlap_server

NOW = datetime(2026, 12, 9, 20, 0, tzinfo=ZoneInfo("Europe/Paris"))
PROMPT = (
    "Lis avec `{{tool:a_mcp:read_thing}}` ou `{{tool:c_mcp:read_thing}}`, "
    "puis `{{tool:read_extra}}` ; `{{tool:read_thing}}` ; `{{tool:ghost}}` ; "
    "`{{tool:c_mcp:ghost}}` ; {{date}}."
)


def test_without_a_session_the_original_name_is_kept():
    assert render_prompt("A {{tool:x}} B {{tool:srv:y}}", NOW) == "A x B y"


def test_the_namer_gives_the_name_and_receives_the_server():
    seen = []

    def namer(server, name):
        seen.append((server, name))
        return f"{server or 'any'}_{name}"

    assert render_prompt("{{tool:s:x}} {{tool:y}}", NOW, namer) == "s_x any_y"
    assert seen == [("s", "x"), (None, "y")]


def test_other_placeholders_and_text_are_left_alone():
    text = "{{date}} {{tool}} {{tool:}} {{tool:a b}} `{x}`"
    assert render_prompt(text, NOW) == "09/12/2026 {{tool}} {{tool:}} {{tool:a b}} `{x}`"


async def test_the_prompt_of_a_session_uses_the_names_the_tools_really_have(tmp_path):
    prompt = tmp_path / "prompt.md"
    prompt.write_text(PROMPT, encoding="utf-8")
    async with RunningDemo() as a, RunningDemo(build=build_overlap_server) as c:
        settings = ChatSettings(
            mcp_url=a.url,
            mcp_name="a_mcp",
            extra_mcp_servers=(McpServer(url=c.url, name="c_mcp"),),
            llm_base_url="http://llm.test/v1",
            llm_model="m",
            llm_api_key="k",
            prompt_file=prompt,
        )
        agent = ChatAgent(settings, model=ScriptedModel([]), now=lambda: NOW)
        async with agent:
            text = agent.system_prompt
    assert "`a_mcp_read_thing` ou `c_mcp_read_thing`" in text  # in conflict: server name in front
    assert "`read_extra`" in text  # unique: unchanged, found without naming the server
    assert "; `read_thing` ;" in text  # ambiguous without a server: left as it is
    assert "`ghost`" in text  # unknown tool: left as it is
    assert "09/12/2026" in text and "{{" not in text
