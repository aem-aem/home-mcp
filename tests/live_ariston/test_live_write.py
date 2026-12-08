"""WRITES to the REAL heater and always restores mode and showers in a `finally`.

Run only with the owner's explicit agreement:
    ARISTON_LIVE=1 ARISTON_LIVE_WRITE=1 uv run pytest tests/live_ariston/test_live_write.py
"""

import pytest

from ariston_mcp import endpoints
from ariston_mcp.models import MANUAL

pytestmark = pytest.mark.ariston_live_write

TEST_SHOWERS = 2  # differs from the usual 1 so that both writes are exercised


async def restore(app, mode: int, showers: int) -> None:
    """Put the original values back, whatever happened (showers first, then the mode)."""
    gateway = await app.service.gateway()
    current_main = await app.service.main_data()
    current = await app.service.showers_data()
    if current.requested != showers:
        await app.client.post(
            endpoints.showers_path(gateway), endpoints.change_body(current.requested, showers)
        )
    if current_main.mode != mode:
        await app.client.post(
            endpoints.mode_path(gateway), endpoints.change_body(current_main.mode, mode)
        )


async def test_manual_mode_round_trip(app, call):
    original_main = await app.service.main_data()
    original = await app.service.showers_data()
    if original.maximum < TEST_SHOWERS:
        pytest.skip("the heater does not allow the test value")
    try:
        preview = await call("set_manual_mode", showers=TEST_SHOWERS)
        assert preview["status"] in ("preview", "unchanged")
        assert (await app.service.main_data()).mode == original_main.mode  # preview wrote nothing

        out = await call("set_manual_mode", showers=TEST_SHOWERS, confirm=True)
        print("live result:", out)
        assert out["status"] in ("applied", "unchanged")
        state = await app.service.read_state()
        assert state["mode"] == "MANUAL" or out.get("pending_sync") is True
        assert (await app.service.main_data()).mode in (MANUAL, original_main.mode)
    finally:
        await restore(app, original_main.mode, original.requested)
    after = await app.service.read_state()
    assert after["showers_requested"] == original.requested
