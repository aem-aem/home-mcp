"""Writes to the REAL portal, always restoring the original state in a `finally`.

Run only on a test account, on purpose:
    SALFELD_LIVE=1 SALFELD_LIVE_WRITE=1 uv run pytest tests/live/test_live_write.py
Tests that briefly block the phone also need SALFELD_LIVE_BLOCK=1.

SALFELD_LIVE_APP (default "ACOVA Control") names the app used for the access-level test.
"""

import asyncio
import os
from datetime import datetime, timedelta

import pytest

pytestmark = pytest.mark.live_write

TEST_DOMAIN = "mcp-live-test.example"


async def test_web_entry_round_trip(app, call):
    device = await app.devices.resolve(None)
    try:
        if await app.actions.get_web_entry(device, TEST_DOMAIN):
            pytest.skip(f"{TEST_DOMAIN} already exists: clean it up first")
        out = await call("set_web_entry", domain=TEST_DOMAIN, access_level="allowed", confirm=True)
        assert out["status"] == "applied" and out["pending_sync"] is False
        out = await call("set_web_entry", domain=TEST_DOMAIN, access_level="blocked", confirm=True)
        assert out["after"] == {"exists": True, "access_level": "blocked"}
    finally:
        if await app.actions.get_web_entry(device, TEST_DOMAIN):
            out = await call("remove_web_entry", domain=TEST_DOMAIN, confirm=True)
            assert out["after"] == {"exists": False, "access_level": None}
    assert await app.actions.get_web_entry(device, TEST_DOMAIN) is None


async def test_app_access_level_round_trip(app, call):
    name = os.environ.get("SALFELD_LIVE_APP", "ACOVA Control")
    device = await app.devices.resolve(None)
    found = await app.actions.find_app(device, name)
    original = found["access_level"]
    if original not in ("allowed", "allowed_plus", "blocked"):
        pytest.skip(f"{name} has level {original}: pick another app with SALFELD_LIVE_APP")
    other = "blocked" if original != "blocked" else "allowed"
    try:
        out = await call(
            "set_app_access_level", app_name=found["package"], access_level=other, confirm=True
        )
        assert out["status"] == "applied" and out["after"] == {"access_level": other}
    finally:
        await call(
            "set_app_access_level", app_name=found["package"], access_level=original, confirm=True
        )
    assert (await app.actions.find_app(device, name))["access_level"] == original


async def test_extension_round_trip(app, call):
    device = await app.devices.resolve(None)
    original = await app.actions.get_extension(device)
    try:
        out = await call("set_extension", minutes=5, confirm=True)
        assert out["status"] == "applied" and out["expected"] == 5
    finally:
        await call("set_extension", minutes=original, confirm=True)
    await asyncio.sleep(3)
    assert await app.actions.get_extension(device) == original


async def test_sync_device(app, call):
    out = await call("sync_device", confirm=True)
    assert out["status"] == "applied"


@pytest.mark.live_block
async def test_block_hold_then_cancel(app, call):
    """Block, make sure the phone gets it, hold it, then lift it.

    SALFELD_LIVE_BLOCK_SECONDS (default 30) is how long the block is held. The block end time is
    the next 5-minute mark at least 5 minutes ahead, but it is cancelled long before that.
    """
    hold = int(os.environ.get("SALFELD_LIVE_BLOCK_SECONDS", "30"))
    device = await app.devices.resolve(None)
    before = await app.actions.get_restriction(device)
    if before["state"] != "none":
        pytest.skip(f"a restriction is already active: {before}")
    now = datetime.now(app.settings.timezone).replace(second=0, microsecond=0) + timedelta(
        minutes=5
    )
    until = now + timedelta(minutes=(-now.minute) % 5)
    stamp = lambda: datetime.now(app.settings.timezone).strftime("%H:%M:%S")  # noqa: E731
    try:
        out = await call("block_device_until", until=until.strftime("%Y-%m-%dT%H:%M"), confirm=True)
        print(f"[{stamp()}] bloqué jusqu'à {until:%H:%M} (portail: {out['after']['state']})")
        assert out["after"]["state"] == "blocked"
        sync = await call("sync_device", confirm=True)  # let the phone receive the block now
        print(f"[{stamp()}] synchronisation: {sync['status']}, pending_sync={sync['pending_sync']}")
        deadline = datetime.now(app.settings.timezone) + timedelta(seconds=hold)
        while datetime.now(app.settings.timezone) < deadline:
            await asyncio.sleep(
                min(10, max(1, (deadline - datetime.now(app.settings.timezone)).total_seconds()))
            )
            state = await app.actions.get_restriction(device)
            print(f"[{stamp()}] attente: {state['state']}")
            assert state["state"] == "blocked", "the block did not hold during the wait"
    finally:
        await app.actions.cancel_until(device)
        print(f"[{stamp()}] annulation envoyée")
    await call("sync_device", confirm=True)  # the phone unblocks without waiting for its next sync
    await asyncio.sleep(3)
    final = await app.actions.get_restriction(device)
    print(f"[{stamp()}] état final: {final['state']}")
    assert final["state"] == "none"
