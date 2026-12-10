"""The Ariston prompt ships inside the package; check it is sound and usable."""

import asyncio
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from mcp_chat.prompt import read_prompt, render_prompt

PROMPT = Path(__file__).parents[2] / "src" / "ariston_mcp" / "prompt.fr.md"
NOW = datetime(2026, 12, 4, 7, 15, tzinfo=ZoneInfo("Europe/Paris"))


def test_the_prompt_renders_with_no_placeholder_left():
    text = render_prompt(read_prompt(PROMPT), NOW)
    assert "{{" not in text and "07:15" in text and "Europe/Paris" in text


def test_the_prompt_teaches_the_preview_then_confirm_flow():
    text = render_prompt(read_prompt(PROMPT), NOW)
    assert "`confirm=true`" in text and "sans" in text
    assert "n'ajoute jamais `confirm=true` de ta propre initiative" in text.lower()


def test_the_prompt_states_the_limits_and_the_pending_case():
    text = render_prompt(read_prompt(PROMPT), NOW)
    for needle in ("mode manuel", "pending_sync", "unchanged", "maximum", "programme", "énergie"):
        assert needle in text, needle


def test_every_tool_the_prompt_names_exists_with_the_arguments_it_uses():
    from ariston_mcp.config import load_settings
    from ariston_mcp.server import build_server

    settings = load_settings(
        {"ARISTON_USER": "u@example.com", "ARISTON_PASSWORD": "pw123456"}, env_file="/nonexistent"
    )
    tools = {t.name: t for t in asyncio.run(build_server(settings).list_tools())}
    text = render_prompt(read_prompt(PROMPT), NOW)
    for name in ("get_status", "set_manual_mode"):
        assert f"`{name}`" in text and name in tools
    assert set(tools["set_manual_mode"].input_schema["properties"]) == {"showers", "confirm"}
