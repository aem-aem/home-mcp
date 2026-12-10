"""Design principle: the generic packages discover MCP servers at run time.

`home_mcp`, `mcp_chat` and `mcp_kit` must not know any server in advance: no name,
no prompt, no prefix, no port. A server's name is its Python package name and
`mcp_kit.ports` is the only place that chooses ports.
"""

import re
from pathlib import Path

import pytest

SRC = Path(__file__).parents[2] / "src"
GENERIC = ("home_mcp", "mcp_chat", "mcp_kit")
KNOWN_SERVERS = re.compile(r"salfeld|ariston|tapo|tplink|velis", re.IGNORECASE)


def sources(package: str):
    return sorted((SRC / package).rglob("*.py")) + sorted((SRC / package).rglob("*.md"))


@pytest.mark.parametrize("package", GENERIC)
def test_the_package_never_mentions_a_concrete_server(package):
    offenders = [
        f"{path.relative_to(SRC)}:{number}"
        for path in sources(package)
        for number, line in enumerate(path.read_text("utf-8").splitlines(), 1)
        if KNOWN_SERVERS.search(line)
    ]
    assert offenders == []


@pytest.mark.parametrize("package", ("home_mcp", "mcp_chat"))
def test_only_mcp_kit_ports_chooses_ports(package):
    """No port number, no port table and no per-server port option outside mcp_kit.ports."""
    for path in sources(package):
        if path.suffix != ".py":
            continue
        text = path.read_text("utf-8")
        assert not re.search(r"\b8\d{3}\b", text), path
        assert not re.search(r"--\w+-port", text), path


def test_the_launcher_asks_mcp_kit_for_its_ports():
    text = (SRC / "home_mcp" / "cli.py").read_text("utf-8")
    assert "allocate_ports" in text
