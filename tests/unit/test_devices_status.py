from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from salfeld_mcp.errors import (
    AmbiguousDeviceError,
    DeviceNotFoundError,
    UnexpectedResponseError,
    UnsupportedDeviceError,
)
from salfeld_mcp.services.devices import DeviceService
from salfeld_mcp.services.status import StatusService

from .fakes import STATUS, FakeClient, device

PARIS = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 11, 28, 18, 0, tzinfo=PARIS)


def svc(devices, status=None):
    routes = {("GET", "service/devices"): devices}
    if status is not None:
        routes[("POST", "cbsync/v2/statusinfo")] = status
    client = FakeClient(routes)
    return client, DeviceService(client, PARIS), StatusService(client, PARIS, lambda: NOW)


async def test_list_devices_shape():
    _, devices, _ = svc([device()])
    out = await devices.list_devices()
    assert out == [
        {
            "id": "dev-1",
            "name": "Test",
            "type": "android",
            "manufacturer": "PRA-LX1 HUAWEI",
            "version": "3.1.1489 / Android 8.0",
            "last_sync": "2026-11-28T17:23:02+01:00",
        }
    ]


async def test_single_device_is_default():
    _, devices, _ = svc([device()])
    assert (await devices.resolve(None)).device_id == "dev-1"


async def test_several_devices_require_a_choice():
    _, devices, _ = svc([device("a", "Emma"), device("b", "Leo")])
    with pytest.raises(AmbiguousDeviceError) as exc:
        await devices.resolve(None)
    assert "Emma" in str(exc.value) and "Leo" in str(exc.value)


async def test_resolve_by_id_and_by_name_ignoring_case():
    _, devices, _ = svc([device("a", "Emma"), device("b", "Leo")])
    assert (await devices.resolve("b")).device_name == "Leo"
    assert (await devices.resolve("  eMMa ")).device_id == "a"


async def test_duplicate_names_are_ambiguous_but_id_still_works():
    _, devices, _ = svc([device("a", "Phone"), device("b", "phone")])
    with pytest.raises(AmbiguousDeviceError):
        await devices.resolve("PHONE")
    assert (await devices.resolve("b")).device_id == "b"


async def test_unknown_device_lists_available_names():
    _, devices, _ = svc([device("a", "Emma")])
    with pytest.raises(DeviceNotFoundError) as exc:
        await devices.resolve("Zoe")
    assert "Emma" in str(exc.value)


async def test_no_devices():
    _, devices, _ = svc([])
    with pytest.raises(DeviceNotFoundError):
        await devices.resolve(None)


async def test_windows_device_rejected_for_android_tools():
    _, devices, _ = svc([device("w", "Desktop", device_type=2)])
    with pytest.raises(UnsupportedDeviceError):
        await devices.resolve("Desktop")
    assert (await devices.resolve("Desktop", android_only=False)).device_id == "w"


async def test_live_list_is_read_each_time():
    client, devices, _ = svc([device()])
    await devices.resolve(None)
    await devices.resolve(None)
    assert [c[1] for c in client.calls].count("service/devices") == 2


async def test_status_normal_state():
    client, devices, status = svc([device()], STATUS)
    s = await status.get_status(await devices.resolve(None))
    assert s["used_today"] == {"seconds": 3900, "text": "1 h 05 min"}
    assert s["remaining_today"]["text"] == "2 h 00 min"
    assert s["extension_minutes"] == 15
    assert s["restriction"] == {"state": "none", "until": None, "raw_code": 0}
    assert s["last_app"]["package"] == "com.github.meypod.al_azan"
    assert s["stale"] is False
    assert s["licence"] == {"days_left": 28, "trial": True, "issue": False}
    call = [c for c in client.calls if c[1] == "cbsync/v2/statusinfo"][0]
    assert call[3] == "dev-1"
    assert call[2] == {"browsertime": "2026-11-28 18:00:00"}


async def test_status_blocked_with_until_time():
    raw = {**STATUS, "untilAction": 2, "untilDateTime": "2026-11-28 20:30:00"}
    _, devices, status = svc([device()], raw)
    s = await status.get_status(await devices.resolve(None))
    assert s["restriction"]["state"] == "blocked"
    assert s["restriction"]["until"] == "2026-11-28T20:30:00+01:00"


async def test_status_unknown_code_is_kept_not_fatal():
    _, devices, status = svc([device()], {**STATUS, "untilAction": 9})
    s = await status.get_status(await devices.resolve(None))
    assert s["restriction"]["state"] == "unknown"
    assert s["restriction"]["raw_code"] == 9


async def test_status_flags_stale_data():
    raw = {**STATUS, "lastAzDateTime": "2026-11-26 10:00:00"}
    _, devices, status = svc([device()], raw)
    s = await status.get_status(await devices.resolve(None))
    assert s["stale"] is True


async def test_status_with_missing_field_names_it():
    raw = {k: v for k, v in STATUS.items() if k != "totalSecondsToday"}
    _, devices, status = svc([device()], raw)
    with pytest.raises(UnexpectedResponseError) as exc:
        await status.get_status(await devices.resolve(None))
    assert exc.value.field == "totalSecondsToday"


async def test_status_ignores_a_stale_end_time_when_nothing_is_active():
    raw = {**STATUS, "untilAction": 0, "untilDateTime": "2026-11-28 19:25:22"}
    _, devices, status = svc([device()], raw)
    s = await status.get_status(await devices.resolve(None))
    assert s["restriction"] == {"state": "none", "until": None, "raw_code": 0}
