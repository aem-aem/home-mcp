import json
from dataclasses import replace

import httpx
import pytest
import respx

from salfeld_mcp.context import AppContext
from salfeld_mcp.portal.client import PortalClient
from salfeld_mcp.server import build_server

from .conftest import BASE_URL, SESSION
from .fakes import STATUS, device


class FakePortal:
    """Portal where `sync` optionally moves the device's last-sync time forward."""

    def __init__(self, advance_on_sync=False, sync_error=None, advance_after_polls=0):
        self.last = "2026-11-28 18:00:00"
        self.advance = advance_on_sync
        self.advance_after_polls = advance_after_polls  # device answers only after N reads
        self.status_reads = 0
        self.synced = False
        self.sync_error = sync_error
        self.syncs = 0
        self.expect_json_flags = []

    async def get(self, path, *, device_id=None, params=None, expect_json=True):
        if path == "service/devices":
            return [device()]
        if path == "action/SyncNowAsync":
            assert device_id == "dev-1"
            self.expect_json_flags.append(expect_json)
            if self.sync_error:
                raise self.sync_error
            self.syncs += 1
            self.synced = True
            self.status_reads = 0
            if self.advance and not self.advance_after_polls:
                self.last = "2026-11-28 18:00:09"
            return ""
        raise AssertionError(f"unexpected GET {path}")

    async def post(self, path, body, *, device_id=None):
        assert path == "cbsync/v2/statusinfo"
        if self.synced:
            self.status_reads += 1
            if (
                self.advance
                and self.advance_after_polls
                and self.status_reads > self.advance_after_polls
            ):
                self.last = "2026-11-28 18:00:09"
        return {**STATUS, "lastAzDateTime": self.last}

    async def aclose(self):
        pass


SLEPT: list[float] = []


async def fake_sleep(seconds):
    SLEPT.append(seconds)  # never really wait in tests


def setup(settings, portal):
    SLEPT.clear()
    app = AppContext.create(settings, client=portal, sleep=fake_sleep)
    return build_server(settings, app), settings.audit_log


async def call(server, **args):
    r = await server.call_tool("sync_device", args)
    return json.loads(r.content[0].text)


def audit(path):
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


async def test_preview_does_not_trigger_a_sync(settings):
    portal = FakePortal()
    server, log = setup(settings, portal)
    out = await call(server)
    assert out["status"] == "preview" and out["confirmation_required"] is True
    assert out["before"] == "2026-11-28T18:00:00+01:00"
    assert portal.syncs == 0 and audit(log) == []


async def test_confirmed_sync_is_triggered_exactly_once(settings):
    portal = FakePortal(advance_on_sync=True)
    server, log = setup(settings, portal)
    out = await call(server, confirm=True)
    assert portal.syncs == 1
    assert portal.expect_json_flags == [False]
    assert out["status"] == "applied" and out["pending_sync"] is False
    assert out["after"] == "2026-11-28T18:00:09+01:00"
    [row] = audit(log)
    assert row["tool"] == "sync_device" and row["result"] == "ok"


async def test_waits_for_a_late_device_answer(settings):
    portal = FakePortal(advance_on_sync=True, advance_after_polls=2)
    server, _ = setup(settings, portal)
    out = await call(server, confirm=True)
    assert out["pending_sync"] is False
    assert out["after"] == "2026-11-28T18:00:09+01:00"
    assert len(SLEPT) == 2 and set(SLEPT) == {3.0}


async def test_sync_never_seen_is_reported_as_pending_after_a_bounded_wait(settings):
    portal = FakePortal(advance_on_sync=False)
    server, log = setup(settings, portal)
    out = await call(server, confirm=True)
    assert portal.syncs == 1
    assert out["status"] == "applied" and out["pending_sync"] is True
    assert "synchronisation" in out["message"]
    assert len(SLEPT) == 5  # bounded: about 15 s in real life
    assert portal.syncs == 1  # waiting never triggers a second sync


async def test_portal_error_is_audited_and_clean(settings):
    portal = FakePortal(sync_error=RuntimeError("portal down"))
    server, log = setup(settings, portal)
    with pytest.raises(Exception, match="inattendue") as exc:
        await call(server, confirm=True)
    assert "portal down" not in str(exc.value)  # internals are not leaked to the assistant
    assert audit(log)[0]["result"] == "error"


async def test_not_registered_in_read_only_mode(settings):
    server, _ = setup(replace(settings, read_only=True), FakePortal())
    with pytest.raises(Exception, match="sync_device"):
        await server.call_tool("sync_device", {"confirm": True})


# --- client: a non-JSON body must not turn a successful trigger into an error ---------------


@pytest.mark.parametrize("body", [b"", b"OK", b"<html>started</html>", b"true"])
async def test_client_accepts_any_body_when_json_is_not_expected(settings, body):
    with respx.mock(assert_all_called=False) as respx_mock:
        await _accepts_any_body(respx_mock, settings, body)


async def _accepts_any_body(respx_mock, settings, body):
    respx_mock.post(f"{BASE_URL}login").respond(json={"sessionID": SESSION})
    respx_mock.get(f"{BASE_URL}login/mfa/status").respond(json={"enabled": False})
    route = respx_mock.get(f"{BASE_URL}action/SyncNowAsync").respond(200, content=body)
    client = PortalClient(settings)
    try:
        await client.get("action/SyncNowAsync", device_id="dev-1", expect_json=False)
    finally:
        await client.aclose()
    assert route.calls[0].request.headers["X-pcId"] == "dev-1"


@respx.mock(assert_all_called=False)
async def test_client_still_rejects_non_json_by_default(respx_mock, settings):
    from salfeld_mcp.errors import UnexpectedResponseError

    respx_mock.post(f"{BASE_URL}login").respond(json={"sessionID": SESSION})
    respx_mock.get(f"{BASE_URL}login/mfa/status").respond(json={"enabled": False})
    respx_mock.get(f"{BASE_URL}x").respond(200, content=b"<html>")
    client = PortalClient(settings)
    try:
        with pytest.raises(UnexpectedResponseError):
            await client.get("x")
    finally:
        await client.aclose()


@respx.mock(assert_all_called=False)
async def test_http_errors_still_fail_when_json_is_not_expected(respx_mock, settings):
    from salfeld_mcp.errors import PortalUnavailableError

    respx_mock.post(f"{BASE_URL}login").respond(json={"sessionID": SESSION})
    respx_mock.get(f"{BASE_URL}login/mfa/status").respond(json={"enabled": False})
    respx_mock.get(f"{BASE_URL}action/SyncNowAsync").mock(return_value=httpx.Response(404))
    client = PortalClient(settings)
    try:
        with pytest.raises(PortalUnavailableError):
            await client.get("action/SyncNowAsync", device_id="d", expect_json=False)
    finally:
        await client.aclose()
