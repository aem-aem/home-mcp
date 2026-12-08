from dataclasses import replace

import pytest

from salfeld_mcp.context import AppContext
from salfeld_mcp.server import build_server
from salfeld_mcp.tools import write_tools

from .fakes import FakeClient, device

# Requirement 8: nothing that deletes, locks out, changes credentials/licence, captures
# screens, or talks to / rings the child's device may ever be registered.
# Compared word by word (split on "_"), so "disable_monitoring_until" is not caught by "ring".
FORBIDDEN_WORDS = {
    "delete",
    "reset",
    "selfcontrol",
    "lockdays",
    "password",
    "mfa",
    "twofactor",
    "licence",
    "license",
    "serial",
    "screenshot",
    "import",
    "message",
    "ring",
    "ringtone",
    "shutdown",
    "gps",
    "location",
    "account",
}


def forbidden_words_in(name: str) -> set[str]:
    return set(name.lower().split("_")) & FORBIDDEN_WORDS


def server_for(settings, **overrides):
    client = FakeClient({("GET", "service/devices"): [device()]})
    s = replace(settings, **overrides)
    return build_server(s, AppContext.create(s, client=client))


@pytest.fixture
def fake_write_tool(monkeypatch):
    def register(server, app):
        @server.tool()
        async def set_extension_probe() -> dict:
            """Probe tool standing in for a write tool."""
            return {"ok": True}

    monkeypatch.setattr(write_tools, "register", register)


async def names(server):
    return {t.name for t in await server.list_tools()}


async def test_write_tools_registered_by_default(settings, fake_write_tool):
    assert "set_extension_probe" in await names(server_for(settings))


async def test_read_only_mode_does_not_register_write_tools(settings, fake_write_tool):
    got = await names(server_for(settings, read_only=True))
    assert "set_extension_probe" not in got
    assert "list_devices" in got  # read tools are still there


async def test_read_only_mode_never_calls_the_write_registration(settings, monkeypatch):
    called = []
    monkeypatch.setattr(write_tools, "register", lambda server, app: called.append(1))
    server_for(settings, read_only=True)
    assert called == []
    server_for(settings, read_only=False)
    assert called == [1]


async def test_no_forbidden_tool_is_registered_in_any_mode(settings):
    for read_only in (True, False):
        for name in await names(server_for(settings, read_only=read_only)):
            assert not forbidden_words_in(name), f"forbidden tool registered: {name}"


def test_forbidden_word_check_itself():
    assert forbidden_words_in("delete_device") == {"delete"}
    assert forbidden_words_in("send_message") == {"message"}
    assert forbidden_words_in("ring_device") == {"ring"}
    assert forbidden_words_in("disable_monitoring_until") == set()
    assert forbidden_words_in("remove_web_entry") == set()
    assert forbidden_words_in("set_extension") == set()
