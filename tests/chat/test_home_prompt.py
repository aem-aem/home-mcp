"""The combined prompt is the Salfeld and Ariston prompts put together: it must not drift."""

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from mcp_chat.prompt import read_prompt, render_prompt

ROOT = Path(__file__).parents[2]
NOW = datetime(2026, 12, 4, 7, 15, tzinfo=ZoneInfo("Europe/Paris"))


def sections(text: str) -> str:
    return text[text.index("\n## ") + 1 :].rstrip("\n")


def test_every_rule_of_both_prompts_is_in_the_combined_one():
    home = (ROOT / "prompts" / "maison.fr.md").read_text()
    for name in ("salfeld", "ariston"):
        assert sections((ROOT / "prompts" / f"{name}.fr.md").read_text()) in home, name


def test_the_combined_prompt_renders_with_no_placeholder_left():
    text = render_prompt(read_prompt(ROOT / "prompts" / "maison.fr.md"), NOW)
    assert "{{" not in text and "07:15" in text and "Europe/Paris" in text
    assert text.count("Nous sommes le") == 1
