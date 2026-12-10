"""System prompt loading. A prompt is a plain text file; a few placeholders are filled in."""

from __future__ import annotations

import importlib.resources
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

DAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
PLACEHOLDERS = ("{{date}}", "{{time}}", "{{weekday}}", "{{timezone}}")
# `{{tool:get_status}}` or `{{tool:my_server:get_status}}`: a tool, by its name on its server.
_TOOL = re.compile(r"\{\{tool:(?:([A-Za-z_][A-Za-z0-9_]*):)?([A-Za-z_][A-Za-z0-9_]*)\}\}")
ToolNamer = Callable[[str | None, str], str]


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


def render_prompt(text: str, now: datetime, tool_name: ToolNamer | None = None) -> str:
    """Fill {{date}}, {{time}}, {{weekday}}, {{timezone}} and {{tool:...}}.

    A tool may be called differently in the session than on its server (two servers with a tool of
    the same name get the name of their server in front). `tool_name(server, name)` gives the name
    it really has; without it, or when it does not know the tool, the original name is kept.
    """
    values = {
        "{{date}}": now.strftime("%d/%m/%Y"),
        "{{time}}": now.strftime("%H:%M"),
        "{{weekday}}": DAYS[now.weekday()],
        "{{timezone}}": str(now.tzinfo) if now.tzinfo else "local",
    }
    for key, value in values.items():
        text = text.replace(key, value)

    def tool(match: re.Match[str]) -> str:
        server, name = match.group(1), match.group(2)
        return tool_name(server, name) if tool_name else name

    return _TOOL.sub(tool, text).strip()
