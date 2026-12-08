import json
from dataclasses import replace

import pytest

from salfeld_mcp.context import AppContext
from salfeld_mcp.server import build_server

from .fakes import device


class FakePortal:
    """Minimal portal for the extension endpoint (a POST replaces the value)."""

    def __init__(self, ext=0, fail_post=False, apply_effect=True, visible_after_reads=0):
        self.ext = ext
        self.visible_after_reads = visible_after_reads  # the value shows up after N reads
        self.pending_value = None
        self.reads_since_post = 0
        self.fail_post = fail_post
        self.apply_effect = apply_effect
        self.posted: list[int] = []

    async def get(self, path, *, device_id=None, params=None):
        if path == "service/devices":
            return [device()]
        if path == "cbsync/allusers/extension":
            if self.pending_value is not None:
                self.reads_since_post += 1
                if self.reads_since_post > self.visible_after_reads:
                    self.ext, self.pending_value = self.pending_value, None
            return {"extTime": self.ext}
        raise AssertionError(f"unexpected GET {path}")

    async def post(self, path, body, *, device_id=None):
        assert path == "cbsync/allusers/extension" and device_id == "dev-1"
        if self.fail_post:
            raise RuntimeError("portal down")
        minutes = body["extTime"]
        self.posted.append(minutes)
        if not self.apply_effect:
            return None
        # the portal replaces the extension, it never adds
        if self.visible_after_reads:
            self.pending_value, self.reads_since_post = minutes, 0
        else:
            self.ext = minutes
        return None

    async def aclose(self):
        pass


SLEPT: list[float] = []


async def fake_sleep(seconds):
    SLEPT.append(seconds)  # tests never really wait


def setup(settings, portal):
    SLEPT.clear()
    app = AppContext.create(settings, client=portal, sleep=fake_sleep)
    return build_server(settings, app), portal, settings.audit_log


async def call(server, **args):
    result = await server.call_tool("set_extension", args)
    return json.loads(result.content[0].text) if hasattr(result, "content") else result


def audit(path):
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


async def test_preview_changes_nothing(settings):
    server, portal, log = setup(settings, FakePortal(ext=10))
    out = await call(server, minutes=30)
    assert out["status"] == "preview" and out["confirmation_required"] is True
    assert out["before"] == 10 and out["after"] == 30
    assert portal.posted == [] and portal.ext == 10
    assert audit(log) == []


@pytest.mark.parametrize(
    "start,wanted", [(0, 20), (15, 20), (15, 5), (45, 0), (0, 480), (20, 20), (0, 0)]
)
async def test_confirmed_write_is_a_single_post_of_the_target_value(settings, start, wanted):
    server, portal, log = setup(settings, FakePortal(ext=start))
    out = await call(server, minutes=wanted, confirm=True)
    assert portal.posted == [wanted]  # one write, no reset to zero first
    assert out["status"] == "applied"
    assert out["before"] == start and out["after"] == wanted
    assert out["pending_sync"] is False
    [row] = audit(log)
    assert row["tool"] == "set_extension" and row["args"] == {"minutes": wanted}
    assert row["before"] == start and row["after"] == wanted


async def test_removing_says_so_in_the_summary(settings):
    server, portal, _ = setup(settings, FakePortal(ext=30))
    out = await call(server, minutes=0, confirm=True)
    assert "Retirer" in out["change"]


async def test_a_lagging_read_never_makes_the_tool_skip_a_write(settings):
    # The extension read can lag behind the portal (value reported by the device), so a
    # request equal to the value we read must still be sent.
    server, portal, log = setup(settings, FakePortal(ext=20))
    await call(server, minutes=20, confirm=True)
    assert portal.posted == [20]
    assert len(audit(log)) == 1


async def test_not_yet_effective_is_reported_as_pending(settings):
    server, portal, log = setup(settings, FakePortal(ext=0, apply_effect=False))
    out = await call(server, minutes=20, confirm=True)
    assert out["status"] == "applied" and out["pending_sync"] is True
    assert "synchronisation" in out["message"]
    assert audit(log)[0]["pending_sync"] is True


@pytest.mark.parametrize("bad", [-1, 481, 100000, 1, 2, 7, 13])
async def test_invalid_minutes_are_rejected_before_any_call(settings, bad):
    server, portal, log = setup(settings, FakePortal())
    with pytest.raises(Exception) as exc:
        await call(server, minutes=bad, confirm=True)
    assert "minutes" in str(exc.value)
    assert portal.posted == [] and audit(log) == []


async def test_portal_failure_is_audited_and_reported_cleanly(settings):
    server, portal, log = setup(settings, FakePortal(fail_post=True))
    with pytest.raises(Exception) as exc:
        await call(server, minutes=10, confirm=True)
    assert "Traceback" not in str(exc.value)
    [row] = audit(log)
    assert row["result"] == "error"


async def test_unknown_device_name_is_refused(settings):
    server, portal, _ = setup(settings, FakePortal())
    with pytest.raises(Exception) as exc:
        await call(server, minutes=5, device="Nope", confirm=True)
    assert "Test" in str(exc.value)
    assert portal.posted == []


async def test_read_only_server_has_no_such_tool(settings):
    server, _, _ = setup(replace(settings, read_only=True), FakePortal())
    with pytest.raises(Exception, match="set_extension"):
        await server.call_tool("set_extension", {"minutes": 5, "confirm": True})


async def test_waits_for_a_value_that_shows_up_late(settings):
    server, portal, log = setup(settings, FakePortal(ext=0, visible_after_reads=2))
    out = await call(server, minutes=20, confirm=True)
    assert out["after"] == 20 and out["pending_sync"] is False
    assert SLEPT == [2.0, 2.0]
    assert portal.posted == [20]  # waiting only reads, it never writes again
    assert audit(log)[0]["pending_sync"] is False


async def test_never_visible_value_stops_waiting_and_is_pending(settings):
    server, portal, _ = setup(settings, FakePortal(ext=0, apply_effect=False))
    out = await call(server, minutes=20, confirm=True)
    assert out["pending_sync"] is True and out["after"] == 0
    assert len(SLEPT) == 3  # bounded: ~6 s in real life
    assert portal.posted == [20]
