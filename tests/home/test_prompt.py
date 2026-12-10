"""The prompt of a session is assembled at run time from what the installed servers ship."""

from pathlib import Path

import home_mcp.prompt as module
from home_mcp.prompt import NO_PROMPT, body_of, build_prompt, scoped, write_prompt
from mcp_kit.discovery import discover
from tests.server_packages import FakeServer

ONE = (
    "# Water\n\nIntro of water.\n\nDate line {{date}}\n\n"
    "## Read\n- use {{tool:get_status}}\n\n## Care\n- be careful\n"
)
TWO = "# Plug\n\nIntro of plug.\n\n## Read\n- use {{tool:get_status}} and {{tool:set_timer}}\n"


def servers(install, *specs):
    install(*specs)
    return discover()


def test_the_body_starts_at_the_first_section(install):
    assert body_of(ONE).startswith("## Read") and "Intro" not in body_of(ONE)
    assert "Date line" not in body_of(ONE) and body_of(ONE).endswith("- be careful")


def test_a_prompt_without_sections_loses_only_its_title():
    assert body_of("# T\n\njust text\n") == "just text"


def test_tools_are_scoped_to_their_server():
    assert (
        scoped("a {{tool:x}} b {{tool:other:y}}", "pkg_mcp")
        == "a {{tool:pkg_mcp:x}} b {{tool:other:y}}"
    )


def test_the_prompt_names_the_servers_by_package_and_has_one_part_each(install):
    found = servers(
        install, FakeServer("water_mcp", prompt=ONE), FakeServer("plug_mcp", prompt=TWO)
    )
    text = build_prompt(found)
    assert "2 serveurs MCP : plug_mcp et water_mcp" in text
    assert "# Plug (`plug_mcp`)" in text and "# Water (`water_mcp`)" in text
    assert "{{tool:water_mcp:get_status}}" in text and "{{tool:plug_mcp:set_timer}}" in text
    assert "{{tool:get_status}}" not in text  # every tool is scoped: two servers may share a name
    assert text.count("Nous sommes le {{weekday}}") == 1 and text.endswith("\n")


def test_the_prompt_explains_how_a_clash_of_names_is_resolved(install):
    text = build_prompt(
        servers(install, FakeServer("a_mcp", prompt=ONE), FakeServer("b_mcp", prompt=TWO))
    )
    assert "`<serveur>_<outil>`" in text


def test_one_server_gets_a_prompt_about_it_alone(install):
    text = build_prompt(servers(install, FakeServer("water_mcp", prompt=ONE)))
    assert "du serveur MCP water_mcp" in text and "ne mélange pas" not in text


def test_the_order_given_is_kept(install):
    found = servers(install, FakeServer("a_mcp", prompt=ONE), FakeServer("b_mcp", prompt=TWO))
    assert build_prompt(found).index("a_mcp`)") < build_prompt(found).index("b_mcp`)")
    assert build_prompt(found[::-1]).index("b_mcp`)") < build_prompt(found[::-1]).index("a_mcp`)")


def test_a_server_without_a_prompt_still_gets_a_part(install):
    text = build_prompt(servers(install, FakeServer("mute_mcp", doc="Mute server.")))
    assert "# Mute server. (`mute_mcp`)" in text and NO_PROMPT in text


def test_nothing_in_the_assembler_knows_a_server_or_a_tool(install):
    """Whatever the servers are, their names only come from what was discovered."""
    text = build_prompt(
        servers(install, FakeServer("zzz_mcp", prompt="# Z\n\nintro\n\n## S\n- {{tool:q}}\n"))
    )
    assert "zzz_mcp" in text and "{{tool:zzz_mcp:q}}" in text


def test_the_prompt_file_is_private_and_holds_the_prompt(install, tmp_path, monkeypatch):
    found = servers(install, FakeServer("water_mcp", prompt=ONE))
    monkeypatch.setattr(module, "GENERATED", str(tmp_path / "state" / "prompt.md"))
    path = write_prompt(found)
    assert Path(path).read_text("utf-8") == build_prompt(found)
    assert (tmp_path / "state" / "prompt.md").stat().st_mode & 0o777 == 0o600
