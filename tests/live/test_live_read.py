"""Read-only checks against the real test account. Never calls a write endpoint."""

import pytest

from salfeld_mcp.config import load_settings

pytestmark = pytest.mark.live


async def test_list_devices(app):
    devices = await app.devices.list_devices()
    assert devices, "the test account should have at least one device"
    first = devices[0]
    assert first["id"] and first["type"] in {"android", "windows"}


async def test_device_status(app):
    device = await app.devices.resolve(None)
    status = await app.status.get_status(device)
    assert status["used_today"]["seconds"] >= 0
    assert status["restriction"]["state"] in {"none", "blocked", "disabled", "unknown"}
    assert status["licence"]["days_left"] is None or status["licence"]["days_left"] >= 0


async def test_no_secret_appears_in_output(app):
    settings = load_settings()
    device = await app.devices.resolve(None)
    blob = repr(await app.devices.list_devices()) + repr(await app.status.get_status(device))
    assert settings.password not in blob
    assert settings.email not in blob


async def test_reports_for_today(app):
    from datetime import date

    device = await app.devices.resolve(None)
    today = date.today()
    dates = await app.reports.usage_dates(device)
    assert isinstance(dates["dates"], list)
    totals = await app.reports.totals(device, today, today)
    assert totals["total_device"]["seconds"] >= 0
    usage = await app.reports.app_usage(device, today, today)
    assert {"apps", "websites", "daily_totals", "truncated"} <= set(usage)
    history = await app.reports.activity_history(device, today, today)
    assert set(history["available"]) == {"apps", "websites", "blocked", "portal"}


async def test_rules_lists(app):
    device = await app.devices.resolve(None)
    apps = await app.rules.list_apps(device)
    assert apps["total"] >= 1
    assert all(item["access_level"] != "unknown" for item in apps["items"]), (
        "an access-level code is missing from portal/codes.py"
    )
    web = await app.rules.list_web_list(device)
    assert all(item["access_level"] != "unknown" for item in web["items"])
    plus = await app.rules.list_allowed_plus(device)
    assert plus["total"] >= 0
    blocked = await app.rules.list_apps(device, access_level_filter="blocked")
    assert all(item["access_level"] == "blocked" for item in blocked["items"])


async def test_device_limits(app):
    device = await app.devices.resolve(None)
    limits = await app.limits.get_limits(device)
    assert isinstance(limits["time_limits_active"], bool)
    assert limits["daily"] is not None and limits["daily"]["seconds"] >= 0
    assert set(limits["per_weekday"]) == {
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    }
