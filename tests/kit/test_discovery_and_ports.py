"""mcp_kit finds the servers at run time and decides their ports."""

import sys

import pytest

from mcp_kit import discovery
from mcp_kit.discovery import GROUP, ServerInfo, discover
from mcp_kit.ports import (
    FIRST_PORT,
    PORT_COUNT,
    NoFreePortError,
    allocate_ports,
    is_free,
    preferred_port,
)
from tests.server_packages import FakeEntryPoint, FakeServer

# --- discovery ---------------------------------------------------------------------------------


def test_the_servers_are_the_ones_declared_in_the_group_sorted_by_name(install):
    install(FakeServer("zeta_mcp"), FakeServer("alpha_mcp"), FakeServer("mid_mcp"))
    assert [s.name for s in discover()] == ["alpha_mcp", "mid_mcp", "zeta_mcp"]


def test_nothing_installed_is_an_empty_list(monkeypatch):
    monkeypatch.setattr(discovery, "entry_points", lambda group: [])
    assert discover() == []


def test_only_the_mcp_kit_group_is_read(monkeypatch):
    seen = []
    monkeypatch.setattr(discovery, "entry_points", lambda group: seen.append(group) or [])
    discover()
    assert seen == [GROUP] == ["mcp_kit.servers"]


def test_the_name_of_a_server_is_the_name_of_its_package_not_its_entry_point(monkeypatch):
    monkeypatch.setattr(
        discovery,
        "entry_points",
        lambda group: [FakeEntryPoint("whatever", "real_pkg_mcp.deep.server:main")],
    )
    [server] = discover()
    assert (server.name, server.module) == ("real_pkg_mcp", "real_pkg_mcp.deep.server")


def test_a_package_declared_twice_is_one_server(monkeypatch):
    monkeypatch.setattr(
        discovery,
        "entry_points",
        lambda group: [
            FakeEntryPoint("a", "dup_mcp.server:main"),
            FakeEntryPoint("b", "dup_mcp.server:main"),
        ],
    )
    assert [s.name for s in discover()] == ["dup_mcp"]


def test_the_command_runs_the_module_with_the_python_of_this_environment():
    assert ServerInfo("x_mcp", "x_mcp.server").command() == [sys.executable, "-m", "x_mcp.server"]


# --- description, prompt, title ----------------------------------------------------------------


def test_the_description_is_the_first_line_of_the_package_docstring(install):
    install(FakeServer("doc_mcp", doc="First line.\n\nSecond paragraph."))
    assert discover()[0].description() == "First line."


def test_a_package_without_docstring_has_an_empty_description(install):
    install(FakeServer("nodoc_mcp"))
    assert discover()[0].description() == ""


def test_the_prompt_is_the_file_the_package_ships(install):
    install(FakeServer("p_mcp", prompt="# Title\n\nIntro\n\n## Section\n- rule\n"))
    server = discover()[0]
    assert server.prompt().startswith("# Title") and server.prompt("en") is None


def test_the_title_comes_from_the_prompt_then_the_description_then_the_name(install):
    install(
        FakeServer("a_mcp", doc="Doc A.", prompt="# Nice title\n\n## S\n"),
        FakeServer("b_mcp", doc="Doc B.", prompt="No title line here\n\n## S\n"),
        FakeServer("c_mcp", doc="Doc C."),
        FakeServer("d_mcp"),
    )
    assert [s.title() for s in discover()] == ["Nice title", "Doc B.", "Doc C.", "d_mcp"]


# --- ports -------------------------------------------------------------------------------------


def free(_port):
    return True


def test_a_server_always_gets_the_same_port_whatever_else_is_installed():
    alone = allocate_ports(["tapo_mcp"], free)
    with_others = allocate_ports(["zzz_mcp", "tapo_mcp", "aaa_mcp"], free)
    assert alone["tapo_mcp"] == with_others["tapo_mcp"] == preferred_port("tapo_mcp")


def test_the_order_the_names_come_in_changes_nothing():
    assert allocate_ports(["b", "a", "c"], free) == allocate_ports(["c", "b", "a"], free)


def test_ports_stay_in_the_range_and_are_distinct():
    names = [f"server_{i}_mcp" for i in range(60)]
    ports = allocate_ports(names, free)
    assert len(set(ports.values())) == 60
    assert all(FIRST_PORT <= p < FIRST_PORT + PORT_COUNT for p in ports.values())


def test_two_names_with_the_same_preferred_port_get_different_ones(monkeypatch):
    import mcp_kit.ports as module

    monkeypatch.setattr(module, "preferred_port", lambda name: FIRST_PORT + 5)
    ports = allocate_ports(["a", "b", "c"], free)
    assert sorted(ports.values()) == [FIRST_PORT + 5, FIRST_PORT + 6, FIRST_PORT + 7]


def test_a_busy_port_is_skipped():
    name = "busy_mcp"
    wanted = preferred_port(name)
    assert allocate_ports([name], lambda p: p != wanted)[name] == wanted + 1 or wanted == (
        FIRST_PORT + PORT_COUNT - 1
    )


def test_the_search_wraps_around_the_end_of_the_range(monkeypatch):
    import mcp_kit.ports as module

    last = FIRST_PORT + PORT_COUNT - 1
    monkeypatch.setattr(module, "preferred_port", lambda name: last)
    ports = allocate_ports(["a", "b"], free)
    assert sorted(ports.values()) == [FIRST_PORT, last]


def test_no_free_port_at_all_is_an_error():
    with pytest.raises(NoFreePortError):
        allocate_ports(["a"], lambda p: False)


def test_a_port_in_use_on_this_machine_is_seen_as_busy():
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        assert is_free(port) is False
    assert is_free(port) is True


def test_the_real_allocation_gives_ports_that_are_free_now():
    ports = allocate_ports(["one_mcp", "two_mcp"])
    assert all(is_free(p) for p in ports.values())
