"""Read-only checks on the real heater: ARISTON_LIVE=1 uv run pytest tests/live_ariston"""

import json

import pytest

pytestmark = pytest.mark.ariston_live


async def test_get_status_is_one_request_and_complete(app, call):
    await app.service.gateway()  # login and gateway discovery outside of what we count
    requests = []

    async def count(request):
        requests.append(request.method + " " + request.url.path)

    app.client._http.event_hooks["request"].append(count)
    await call("get_status")  # opens the session: login + 1 read
    requests.clear()
    out = await call("get_status")
    assert set(out) == {"mode", "heating", "showers_ready"}
    assert isinstance(out["heating"], bool) and isinstance(out["showers_ready"], int)
    assert isinstance(out["mode"]["code"], int) and out["mode"]["name"]
    assert len(requests) == 1 and requests[0].startswith("GET ")


async def test_no_secret_in_the_output(app, call):
    out = json.dumps(await call("get_status"))
    s = app.settings
    for secret in (s.user, s.password, s.gateway_id or "-----"):
        assert secret not in out


async def test_the_write_preview_changes_nothing(app, call):
    before = await app.service.read_state()
    out = await call("set_manual_mode", showers=1)
    assert out["status"] in ("preview", "unchanged")
    assert await app.service.read_state() == before
