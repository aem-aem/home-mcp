"""The system prompt of `home-chat`, assembled at run time from the prompts the servers ship.

Each installed MCP server may ship `prompt.<language>.md` (see `mcp_kit.discovery`). The prompt of
a session is the sections of the prompts of the servers that are started, put together under one
introduction. Nothing here names a server or a tool: a tool is written `{{tool:name}}` in the prompt
of its server and is given the name it really has in the session by the agent (`mcp_chat`), which
knows, once the servers are connected, which tools had to be renamed.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from mcp_kit.discovery import DEFAULT_LANGUAGE, ServerInfo

GENERATED = "~/.local/state/home-mcp/prompt.md"
_UNSCOPED_TOOL = re.compile(r"\{\{tool:([A-Za-z_][A-Za-z0-9_]*)\}\}")
NO_PROMPT = (
    "Ce serveur ne fournit pas de consignes particulières : utilise ses outils d'après leur "
    "description, et demande l'accord du parent avant toute modification."
)


def body_of(prompt: str) -> str:
    """A server prompt without its title and introduction: from its first `## ` heading on."""
    if "\n## " in prompt:
        return prompt[prompt.index("\n## ") + 1 :].rstrip("\n")
    lines = prompt.strip().splitlines()
    return "\n".join(lines[1:] if lines and lines[0].startswith("# ") else lines).strip()


def scoped(body: str, server: str) -> str:
    """`{{tool:x}}` becomes `{{tool:<server>:x}}`: in a prompt of several servers, say whose x."""
    return _UNSCOPED_TOOL.sub(lambda m: f"{{{{tool:{server}:{m.group(1)}}}}}", body)


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " et " + names[-1]


def build_prompt(servers: list[ServerInfo], language: str = DEFAULT_LANGUAGE) -> str:
    """The prompt for these servers, in the order given."""
    names = [s.name for s in servers]
    if len(servers) == 1:
        intro = f"Tu disposes des outils du serveur MCP {names[0]}."
    else:
        intro = (
            f"Tu disposes des outils de {len(servers)} serveurs MCP : {_join(names)}. "
            "Chaque partie ci-dessous donne les règles de l'un d'eux : pour chaque demande, "
            "utilise les outils du bon serveur et ne mélange pas leurs règles. Quand deux "
            "serveurs ont un outil de même nom, le nom de chacun commence par celui de son "
            "serveur (`<serveur>_<outil>`)."
        )
    parts = [
        "Tu es l'assistant d'un particulier. "
        + intro
        + " Réponds en français, simplement, sans jargon technique.",
        "Nous sommes le {{weekday}} {{date}}, il est {{time}} (fuseau {{timezone}}). "
        "Toutes les heures que tu lis ou que tu écris sont à ce fuseau.",
    ]
    for server in servers:
        prompt = server.prompt(language)
        body = scoped(body_of(prompt), server.name) if prompt else NO_PROMPT
        parts.append(f"# {server.title(language)} (`{server.name}`)\n\n{body}")
    return "\n\n".join(parts) + "\n"


def write_prompt(servers: list[ServerInfo], language: str = DEFAULT_LANGUAGE) -> str:
    """Write the prompt of these servers to a private file; returns its path."""
    target = Path(GENERATED).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(build_prompt(servers, language))
    return str(target)
