"""Fake MCP server packages, installed for the length of a test (no real server involved).

The `install` fixture is provided by `tests/conftest.py`."""

from __future__ import annotations

import importlib
import sys
from dataclasses import dataclass, field

from mcp_kit import discovery


@dataclass
class FakeServer:
    """A package that declares itself in the `mcp_kit.servers` group."""

    name: str
    doc: str = ""
    prompt: str | None = None  # contents of prompt.fr.md
    module: str = "server"
    extra_files: dict[str, str] = field(default_factory=dict)


@dataclass
class FakeEntryPoint:
    name: str
    value: str


def make_installer(tmp_path, monkeypatch):
    """`install(FakeServer(...), ...)` makes these packages importable and discoverable."""
    site = tmp_path / "fake-site"
    site.mkdir()
    monkeypatch.syspath_prepend(str(site))
    declared: list[FakeEntryPoint] = []
    created: list[str] = []

    def do(*servers: FakeServer):
        for server in servers:
            package = site / server.name
            package.mkdir()
            doc = f'"""{server.doc}"""\n' if server.doc else ""
            (package / "__init__.py").write_text(doc, encoding="utf-8")
            (package / f"{server.module}.py").write_text(
                "def main():\n    pass\n", encoding="utf-8"
            )
            if server.prompt is not None:
                (package / "prompt.fr.md").write_text(server.prompt, encoding="utf-8")
            for filename, text in server.extra_files.items():
                (package / filename).write_text(text, encoding="utf-8")
            declared.append(FakeEntryPoint(server.name, f"{server.name}.{server.module}:main"))
            created.append(server.name)
        importlib.invalidate_caches()
        monkeypatch.setattr(
            discovery,
            "entry_points",
            lambda group: list(declared) if group == discovery.GROUP else [],
        )

    return do, created


def forget(created):
    for name in created:
        for loaded in [m for m in sys.modules if m == name or m.startswith(name + ".")]:
            del sys.modules[loaded]
