"""The Salfeld prompt ships inside the package; check it is sound and usable."""

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from mcp_chat.prompt import read_prompt, render_prompt

PROMPT = Path(__file__).parents[2] / "src" / "salfeld_mcp" / "prompt.fr.md"
NOW = datetime(2026, 11, 28, 18, 30, tzinfo=ZoneInfo("Europe/Paris"))


def test_the_prompt_renders_with_no_placeholder_left():
    text = render_prompt(read_prompt(PROMPT), NOW)
    assert "{{" not in text
    assert "samedi 28/11/2026" in text and "18:30" in text and "Europe/Paris" in text


def test_the_prompt_teaches_the_preview_then_confirm_flow():
    text = read_prompt(PROMPT)
    assert "sans" in text and "`confirm`" in text and "`confirm=true`" in text
    assert "n'ajoute jamais `confirm=true` de ta propre initiative" in text.lower().replace(
        "N'a", "n'a"
    )


def test_the_prompt_states_the_rules_the_server_enforces():
    text = read_prompt(PROMPT)
    for needle in (
        "par pas de 5",
        "480",
        "remplace",
        "7 jours",
        "allowed_plus",
        "AAAA-MM-JJTHH:MM",
    ):
        assert needle in text, needle


def test_every_tool_name_it_relies_on_exists_on_the_server():
    """The prompt names the confirmation argument and the sync tool: they must exist."""
    import asyncio

    from salfeld_mcp.config import load_settings
    from salfeld_mcp.server import build_server

    settings = load_settings(
        {"SALFELD_EMAIL": "a@b.c", "SALFELD_PASSWORD": "pw123456"}, env_file="/nonexistent"
    )
    tools = asyncio.run(build_server(settings).list_tools())
    names = {t.name for t in tools}
    assert "sync_device" in names
    write_tools = [t for t in tools if not t.annotations.read_only_hint]
    assert all("confirm" in t.input_schema["properties"] for t in write_tools)
