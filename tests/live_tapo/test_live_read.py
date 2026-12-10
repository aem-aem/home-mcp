"""Read-only checks on the real plug: TAPO_LIVE=1 uv run pytest tests/live_tapo

Behind an HTTPS proxy that cannot verify TP-Link's private CA, bypass it:
    NO_PROXY=tplinkcloud.com TAPO_LIVE=1 uv run pytest tests/live_tapo
"""

import json

import pytest

pytestmark = pytest.mark.tapo_live


async def test_status_is_complete_or_the_plug_is_reported_offline(call):
    out = await call("get_status")
    assert {"name", "online", "on", "timer"} <= set(out)
    if out["online"]:
        assert isinstance(out["on"], bool)
    else:
        assert out["on"] is None and "hors ligne" in out["message"]


async def test_get_timer_is_one_request_and_never_fails(app, call):
    await call("get_timer")  # opens the session and finds the plug
    requests = []

    async def count(request):
        requests.append(request.url.path)

    app.client._http.event_hooks["request"].append(count)
    out = await call("get_timer")
    assert out["online"] in (True, False) and "timer" in out
    assert len(requests) == 1


async def test_no_secret_in_the_outputs(app, call):
    text = json.dumps([await call("get_status"), await call("get_timer")])
    plug = await app.service.plug()
    for secret in (app.settings.user, app.settings.password, plug.device_id):
        assert secret not in text


async def test_the_write_preview_changes_nothing(call):
    from mcp.server.mcpserver.exceptions import ToolError

    before = await call("get_status")
    try:
        out = await call("set_status", state="on")
    except ToolError as exc:  # an offline plug is refused before anything is sent
        assert "hors ligne" in str(exc)
        return
    assert out["status"] in ("preview", "unchanged")
    assert await call("get_status") == before
