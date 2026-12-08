import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from salfeld_mcp.context import AppContext
from salfeld_mcp.server import build_server

from .fakes import STATUS, device

PARIS = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 11, 28, 18, 0, tzinfo=PARIS)
SENTINEL = "2017-01-01 00:00:00"


class FakePortal:
    """Portal with a block/disable state, driven by POST cbsettings like the real one."""

    def __init__(self, action=0, until=SENTINEL, apply_effect=True, visible_after_reads=0):
        self.action, self.until = action, until
        self.apply_effect = apply_effect
        self.visible_after_reads = visible_after_reads
        self.posts: list[dict] = []
        self._pending = None
        self._reads = 0

    async def get(self, path, *, device_id=None, params=None, expect_json=True):
        assert path == "service/devices"
        return [device()]

    async def post(self, path, body, *, device_id=None):
        if path == "cbsync/v2/statusinfo":
            if self._pending is not None:
                self._reads += 1
                if self._reads > self.visible_after_reads:
                    (self.action, self.until), self._pending = self._pending, None
            return {**STATUS, "untilAction": self.action, "untilDateTime": self.until}
        assert path == "cbsettings" and device_id == "dev-1"
        self.posts.append(body)
        if not self.apply_effect:
            return None
        if "untilaction" in body:  # the client spells the "undo" key in lowercase
            new = (0, SENTINEL)
        else:
            new = (body["untilAction"], body["untilDateTime"])
        if self.visible_after_reads:
            self._pending, self._reads = new, 0
        else:
            self.action, self.until = new
        return None

    async def aclose(self):
        pass


SLEPT: list[float] = []


async def fake_sleep(seconds):
    SLEPT.append(seconds)


def setup(settings, portal):
    SLEPT.clear()
    app = AppContext.create(settings, client=portal, now=lambda: NOW, sleep=fake_sleep)
    return build_server(settings, app), settings.audit_log


async def call(server, tool, **args):
    r = await server.call_tool(tool, args)
    return json.loads(r.content[0].text)


def audit(path):
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


# --- block_device_until ----------------------------------------------------------------------


async def test_block_preview_shows_resolved_time_and_writes_nothing(settings):
    portal = FakePortal()
    server, log = setup(settings, portal)
    out = await call(server, "block_device_until", until="2026-11-28T20:30")
    assert out["status"] == "preview" and out["confirmation_required"] is True
    assert out["before"] == {"state": "none", "until": None}
    assert out["after"] == {"state": "blocked", "until": "2026-11-28T20:30:00+01:00"}
    assert out["details"]["until_resolved"] == "2026-11-28T20:30:00+01:00"
    assert out["details"]["timezone"] == "Europe/Paris"
    assert out["details"]["in"] == "2 h 30 min"
    assert "plus utiliser" in out["details"]["warning"]
    assert portal.posts == [] and audit(log) == []


async def test_block_sends_exactly_what_the_web_client_sends(settings):
    portal = FakePortal()
    server, _ = setup(settings, portal)
    await call(server, "block_device_until", until="2026-11-28T20:30", confirm=True)
    assert portal.posts == [
        {
            "neverBlockAlwaysAllowed": False,
            "untilAction": 2,
            "untilDateTime": "2026-11-28 20:30:00",
            "customBlockMsg": "",
        }
    ]


async def test_block_applies_rereads_and_audits(settings):
    portal = FakePortal()
    server, log = setup(settings, portal)
    out = await call(
        server, "block_device_until", until="2026-11-28T20:30", allow_plus_apps=True, confirm=True
    )
    assert out["status"] == "applied" and out["pending_sync"] is False
    assert out["after"] == {"state": "blocked", "until": "2026-11-28T20:30:00+01:00"}
    assert portal.posts[0]["neverBlockAlwaysAllowed"] is True
    [row] = audit(log)
    assert row["tool"] == "block_device_until"
    assert row["args"] == {"until": "2026-11-28T20:30:00+01:00", "allow_plus_apps": True}


@pytest.mark.parametrize(
    "bad,match",
    [
        ("2026-11-28T17:00", "futur"),
        ("2026-11-28T18:00", "futur"),
        ("2026-12-06T09:00", "7 jours"),
        ("2026-11-28T20:07", "multiple de 5"),
        ("2026-11-28T20:30:30", "multiple de 5"),
        ("tomorrow", "ISO"),
        ("", "obligatoire"),
    ],
)
async def test_invalid_until_is_rejected_before_any_portal_write(settings, bad, match):
    portal = FakePortal()
    server, log = setup(settings, portal)
    with pytest.raises(Exception, match=match):
        await call(server, "block_device_until", until=bad, confirm=True)
    assert portal.posts == [] and audit(log) == []


async def test_block_waits_for_a_late_portal_state(settings):
    portal = FakePortal(visible_after_reads=2)
    server, _ = setup(settings, portal)
    out = await call(server, "block_device_until", until="2026-11-28T20:30", confirm=True)
    assert out["pending_sync"] is False and out["after"]["state"] == "blocked"
    assert SLEPT == [2.0, 2.0] and len(portal.posts) == 1


async def test_block_never_visible_is_pending_after_a_bounded_wait(settings):
    portal = FakePortal(apply_effect=False)
    server, log = setup(settings, portal)
    out = await call(server, "block_device_until", until="2026-11-28T20:30", confirm=True)
    assert out["status"] == "applied" and out["pending_sync"] is True
    assert out["after"] == {"state": "none", "until": None}
    assert len(SLEPT) == 3 and len(portal.posts) == 1
    assert audit(log)[0]["pending_sync"] is True


async def test_block_replaces_an_existing_disable(settings):
    portal = FakePortal(action=1, until="2026-11-29 08:00:00")
    server, _ = setup(settings, portal)
    out = await call(server, "block_device_until", until="2026-11-28T19:00", confirm=True)
    assert out["before"] == {"state": "disabled", "until": "2026-11-29T08:00:00+01:00"}
    assert out["after"]["state"] == "blocked"


# --- disable_monitoring_until ---------------------------------------------------------------


async def test_disable_uses_action_one_and_never_the_allowed_plus_flag(settings):
    portal = FakePortal()
    server, _ = setup(settings, portal)
    prev = await call(server, "disable_monitoring_until", until="2026-11-30T08:00")
    assert prev["status"] == "preview" and "aucune limite" in prev["details"]["warning"]
    assert portal.posts == []
    out = await call(server, "disable_monitoring_until", until="2026-11-30T08:00", confirm=True)
    assert portal.posts == [
        {
            "neverBlockAlwaysAllowed": False,
            "untilAction": 1,
            "untilDateTime": "2026-11-30 08:00:00",
            "customBlockMsg": "",
        }
    ]
    assert out["after"] == {"state": "disabled", "until": "2026-11-30T08:00:00+01:00"}


async def test_disable_validates_like_block(settings):
    portal = FakePortal()
    server, _ = setup(settings, portal)
    with pytest.raises(Exception, match="multiple de 5"):
        await call(server, "disable_monitoring_until", until="2026-11-30T08:03", confirm=True)
    assert portal.posts == []


# --- cancel_block -----------------------------------------------------------------------------


async def test_cancel_lifts_a_block(settings):
    portal = FakePortal(action=2, until="2026-11-28 20:30:00")
    server, log = setup(settings, portal)
    prev = await call(server, "cancel_block")
    assert prev["before"]["state"] == "blocked" and portal.posts == []
    out = await call(server, "cancel_block", confirm=True)
    assert portal.posts == [{"untilaction": 0}]
    assert out["after"] == {"state": "none", "until": None} and out["pending_sync"] is False
    assert audit(log)[0]["tool"] == "cancel_block"


async def test_cancel_when_nothing_is_active_is_flagged_but_still_allowed(settings):
    portal = FakePortal()
    server, _ = setup(settings, portal)
    prev = await call(server, "cancel_block")
    assert prev["details"]["nothing_active_now"] is True
    await call(server, "cancel_block", confirm=True)
    assert portal.posts == [{"untilaction": 0}]  # a stale read must never block a lift


async def test_cancel_works_whatever_the_restriction_state(settings):
    portal = FakePortal(action=1, until="2026-11-29 08:00:00")
    server, _ = setup(settings, portal)
    out = await call(server, "cancel_block", confirm=True)
    assert out["before"]["state"] == "disabled" and out["after"]["state"] == "none"


async def test_unknown_restriction_code_does_not_break_cancel(settings):
    portal = FakePortal(action=9, until="2026-11-28 20:30:00")
    server, _ = setup(settings, portal)
    prev = await call(server, "cancel_block")
    assert prev["before"]["state"] == "unknown"
    out = await call(server, "cancel_block", confirm=True)
    assert out["after"]["state"] == "none"


async def test_block_accepts_a_five_minute_end_time(settings):
    portal = FakePortal()
    server, _ = setup(settings, portal)
    out = await call(server, "block_device_until", until="2026-11-28T18:35", confirm=True)
    assert portal.posts[0]["untilDateTime"] == "2026-11-28 18:35:00"
    assert out["after"] == {"state": "blocked", "until": "2026-11-28T18:35:00+01:00"}


async def test_stale_end_time_after_a_cancel_is_not_a_pending_sync(settings):
    """Seen live: after a cancel the portal keeps the old end time with untilAction=0."""
    portal = FakePortal(action=1, until="2026-11-28 19:25:00")

    original = portal.post

    async def post(path, body, *, device_id=None):
        if path == "cbsettings" and "untilaction" in body:
            portal.posts.append(body)
            portal.action = 0  # end time left untouched, like the real portal
            return None
        return await original(path, body, device_id=device_id)

    portal.post = post
    server, log = setup(settings, portal)
    out = await call(server, "cancel_block", confirm=True)
    assert portal.until == "2026-11-28 19:25:00"  # still stored by the portal
    assert out["after"] == {"state": "none", "until": None}
    assert out["pending_sync"] is False
    assert audit(log)[0]["pending_sync"] is False


async def test_preview_does_not_show_a_stale_end_time(settings):
    portal = FakePortal(action=0, until="2026-11-28 19:25:00")
    server, _ = setup(settings, portal)
    out = await call(server, "block_device_until", until="2026-11-28T20:30")
    assert out["before"] == {"state": "none", "until": None}
