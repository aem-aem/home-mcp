"""WRITES to the REAL plug and always puts it back in a `finally`.

Run only with the owner's explicit agreement (the plug is switched for a few seconds):
    TAPO_LIVE=1 TAPO_LIVE_WRITE=1 uv run pytest tests/live_tapo/test_live_write.py
"""

import pytest

from tapo_mcp import endpoints

pytestmark = pytest.mark.tapo_live_write


async def restore(app, was_on: bool) -> None:
    """Put the plug back as it was and remove every countdown rule (there was none before)."""
    plug = await app.service.plug()
    send = app.client.passthrough
    rules = await app.service._rules()
    if rules:
        await send(
            plug.device_id,
            endpoints.REMOVE_COUNTDOWN,
            endpoints.countdown_remove_params([r.rule_id for r in rules]),
            write=True,
        )
    if (await app.service._info()).on != was_on:
        await send(
            plug.device_id, endpoints.SET_DEVICE_INFO, endpoints.power_params(was_on), write=True
        )


async def test_power_and_timer_round_trip(app, call):
    start = await call("get_status")
    if not start["online"]:
        pytest.skip("the plug is offline")
    if start["timer"] is not None:
        pytest.skip("a timer is already set on the plug: it would be lost by this test")
    was_on = start["on"]
    other = "off" if was_on else "on"
    same = "on" if was_on else "off"
    try:
        # 1. flip the plug, then flip it back (confirmed writes, read back)
        out = await call("set_status", state=other, confirm=True)
        assert out["status"] == "applied", out
        assert (await call("get_status"))["on"] is (not was_on)

        # 2. a timer that would leave the plug as it is, so it cannot matter if it fires
        out = await call("set_timer", state=same, minutes=60, confirm=True)
        print("live set_timer:", out)
        assert out["status"] == "applied", out
        timer = (await call("get_timer"))["timer"]
        assert (
            timer is not None and timer["state"] == same and 55 <= timer["remaining_minutes"] <= 60
        )

        # 3. replace it, then cancel it
        out = await call("set_timer", state=same, minutes=30, confirm=True)
        assert out["status"] == "applied", out
        assert (await call("get_timer"))["timer"]["remaining_minutes"] <= 30
        out = await call("set_timer", state=same, minutes=0, confirm=True)
        assert out["status"] == "applied" and (await call("get_timer"))["timer"] is None
    finally:
        await restore(app, was_on)
    after = await call("get_status")
    assert after["on"] is was_on and after["timer"] is None
