"""System prompt loading. A prompt is a plain text file; a few placeholders are filled in."""

from __future__ import annotations

import importlib.resources
from datetime import datetime
from pathlib import Path

DAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
PLACEHOLDERS = ("{{date}}", "{{time}}", "{{weekday}}", "{{timezone}}")


class PromptError(Exception):
    """The prompt file can not be read."""


def default_prompt_text() -> str:
    return (importlib.resources.files("mcp_chat") / "prompts" / "default.md").read_text("utf-8")


def read_prompt(path: Path | None) -> str:
    """The raw text of the prompt file (or of the built-in default)."""
    if path is None:
        return default_prompt_text()
    try:
        text = Path(path).expanduser().read_text("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise PromptError(
            f"Impossible de lire le prompt {str(path)!r} ({type(exc).__name__})"
        ) from None
    if not text.strip():
        raise PromptError(f"Le prompt {str(path)!r} est vide")
    return text


def render_prompt(text: str, now: datetime) -> str:
    """Fill {{date}}, {{time}}, {{weekday}} and {{timezone}}; leave anything else untouched."""
    values = {
        "{{date}}": now.strftime("%d/%m/%Y"),
        "{{time}}": now.strftime("%H:%M"),
        "{{weekday}}": DAYS[now.weekday()],
        "{{timezone}}": str(now.tzinfo) if now.tzinfo else "local",
    }
    for key, value in values.items():
        text = text.replace(key, value)
    return text.strip()
