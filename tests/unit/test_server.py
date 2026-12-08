import pytest

from salfeld_mcp.context import AppContext
from salfeld_mcp.server import build_server

from .fakes import STATUS, FakeClient, device

EXPECTED_READ_TOOLS = {
    "list_devices",
    "get_device_status",
    "get_usage_totals",
    "get_app_usage",
    "get_usage_dates",
    "get_activity_history",
    "list_apps",
    "list_allowed_plus",
    "list_web_list",
    "get_device_limits",
}


def make_server(settings, devices=None):
    client = FakeClient(
        {
            ("GET", "service/devices"): devices if devices is not None else [device()],
            ("POST", "cbsync/v2/statusinfo"): STATUS,
        }
    )
    app = AppContext.create(settings, client=client)
    return build_server(settings, app), client


EXPECTED_WRITE_TOOLS = {
    "set_extension",
    "sync_device",
    "block_device_until",
    "disable_monitoring_until",
    "cancel_block",
    "set_web_entry",
    "remove_web_entry",
    "set_app_access_level",
}


async def test_registers_expected_tools_with_correct_hints(settings):
    server, _ = make_server(settings)
    tools = {t.name: t for t in await server.list_tools()}
    assert set(tools) == EXPECTED_READ_TOOLS | EXPECTED_WRITE_TOOLS
    for name, tool in tools.items():
        assert tool.annotations.read_only_hint is (name in EXPECTED_READ_TOOLS), name
    for name in EXPECTED_WRITE_TOOLS:
        assert tools[name].annotations.destructive_hint is False


async def test_read_only_setting_leaves_only_read_tools(settings):
    from dataclasses import replace

    ro = replace(settings, read_only=True)
    server, _ = make_server(ro)
    tools = {t.name: t for t in await server.list_tools()}
    assert set(tools) == EXPECTED_READ_TOOLS
    assert all(t.annotations.read_only_hint is True for t in tools.values())


async def test_tool_call_returns_structured_data(settings):
    server, _ = make_server(settings)
    result = await server.call_tool("get_device_status", {})
    text = str(result)
    assert "1 h 05 min" in text
    assert "Al-Azan" in text


async def test_tool_errors_are_clean(settings):
    server, _ = make_server(settings, devices=[device("a", "Emma"), device("b", "Leo")])
    with pytest.raises(Exception) as exc:
        await server.call_tool("get_device_status", {})
    assert "Emma" in str(exc.value) and "Leo" in str(exc.value)
    assert "Traceback" not in str(exc.value)
