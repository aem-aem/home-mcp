"""Find the MCP servers installed in this environment, at run time.

Nothing here (nor in the tools built on it) knows which servers exist. A package that provides an
MCP server declares it in its `pyproject.toml`:

    [project.entry-points."mcp_kit.servers"]
    my_package = "my_package.server:main"

and follows three conventions:

* **Its name is the name of its Python package** (`my_package`): the menu shows it, the logs and
  the prompts call it that, and its tools are prefixed with it if two servers share a tool name.
* **It can be run with `python -m my_package.server`** (the module of the entry point), speaking
  MCP on stdin/stdout by default and Streamable HTTP with `--transport streamable-http --port N`.
* **It may ship its system prompt** as `prompt.<language>.md` next to its `__init__.py`: a title
  line (`# Title`), an introduction, then `## ` sections. Tools are named in it as `{{tool:name}}`
  (the agent replaces that by the name the tool really has in this session).
"""

from __future__ import annotations

import importlib
import importlib.resources
import sys
from dataclasses import dataclass
from importlib.metadata import entry_points

GROUP = "mcp_kit.servers"
DEFAULT_LANGUAGE = "fr"


@dataclass(frozen=True)
class ServerInfo:
    """One installed MCP server."""

    name: str  # the Python package, which is also the name of the server
    module: str  # the module that runs it: `python -m <module>`

    def command(self) -> list[str]:
        """The command that starts it (stdio by default)."""
        return [sys.executable, "-m", self.module]

    def description(self) -> str:
        """First line of the package's docstring (empty if it has none)."""
        doc = importlib.import_module(self.name).__doc__ or ""
        return doc.strip().splitlines()[0].strip() if doc.strip() else ""

    def prompt(self, language: str = DEFAULT_LANGUAGE) -> str | None:
        """The prompt the package ships for this language, or None."""
        resource = importlib.resources.files(self.name) / f"prompt.{language}.md"
        try:
            return resource.read_text(encoding="utf-8")
        except OSError, UnicodeDecodeError:
            return None

    def title(self, language: str = DEFAULT_LANGUAGE) -> str:
        """The `# Title` line of its prompt, else its description, else its name."""
        text = self.prompt(language)
        if text:
            first = text.lstrip().splitlines()[0] if text.strip() else ""
            if first.startswith("# "):
                return first[2:].strip()
        return self.description() or self.name


def discover() -> list[ServerInfo]:
    """Every server declared in the `mcp_kit.servers` group, sorted by name."""
    found: dict[str, ServerInfo] = {}
    for entry in entry_points(group=GROUP):
        module = entry.value.split(":", 1)[0].strip()
        name = module.split(".", 1)[0]
        found.setdefault(name, ServerInfo(name=name, module=module))
    return [found[name] for name in sorted(found)]
