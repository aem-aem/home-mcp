from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from salfeld_mcp.errors import UnexpectedResponseError
from salfeld_mcp.format import (
    duration,
    humanize,
    is_stale,
    normalize_until,
    parse_history_stamp,
    parse_portal_time,
)
from salfeld_mcp.portal.models import (
    AppEntry,
    DeviceInfo,
    PeriodTotals,
    StatusInfo,
    UsageReport,
    parse_list,
    parse_model,
)

PARIS = ZoneInfo("Europe/Paris")

DEVICE = {
    "deviceId": "dev-1",
    "deviceType": 30,
    "deviceName": "Test",
    "versionInfo": "3.1.1489|Android 8.0",
    "manufacturer": "PRA-LX1|HUAWEI",
    "lastHistory": "2026-11-28-17-23-02",
    "lastUser": "",
    "users": [],
    "somethingNew": 1,
}

STATUS = {
    "totalSecondsToday": 13,
    "totalDayRemaining": 86340,
    "extTime": 0,
    "untilAction": 0,
    "untilDateTime": "2017-01-01 00:00:00",
    "lastAppName": "Al-Azan",
    "isInUse": False,
    "battery": 78,
    "licDays": 28,
    "licTrial": True,
    "lastAzDateTime": "2026-11-28 17:23:02",
}


def test_device_parses_and_keeps_unknown_fields():
    d = parse_model(DeviceInfo, DEVICE, "service/devices")
    assert d.device_id == "dev-1" and d.is_android
    assert d.model_extra["somethingNew"] == 1


def test_windows_device_type():
    d = parse_model(DeviceInfo, {**DEVICE, "deviceType": 2}, "service/devices")
    assert not d.is_android


def test_missing_required_field_names_endpoint_and_field():
    bad = {k: v for k, v in STATUS.items() if k != "extTime"}
    with pytest.raises(UnexpectedResponseError) as exc:
        parse_model(StatusInfo, bad, "cbsync/v2/statusinfo")
    assert exc.value.endpoint == "cbsync/v2/statusinfo"
    assert exc.value.field == "extTime"
    assert "extTime" in str(exc.value)


def test_non_object_and_non_list_are_rejected():
    with pytest.raises(UnexpectedResponseError):
        parse_model(StatusInfo, [], "x")
    with pytest.raises(UnexpectedResponseError):
        parse_list(DeviceInfo, {"a": 1}, "x")


def test_list_error_points_at_index():
    with pytest.raises(UnexpectedResponseError) as exc:
        parse_list(AppEntry, [{"entry": "ok", "kind": 0}, {"entry": "no kind"}], "applist/cb")
    assert exc.value.field == "[1].kind"


def test_null_list_is_empty():
    assert parse_list(DeviceInfo, None, "service/devices") == []


def test_totals_and_report_defaults():
    t = parse_model(PeriodTotals, {"totalDevice": 13}, "cbusage/totaltimesperiod")
    assert t.total_device == 13 and t.total_allowed_plus == 0
    r = parse_model(
        UsageReport,
        {
            "logs": [
                {
                    "Entry": "Child Control",
                    "pkgName": "com.salfeld.cb3",
                    "Period": "<1 min",
                    "percent": 100,
                }
            ]
        },
        "cbusage/bydatesall",
    )
    assert r.logs[0].entry == "Child Control" and r.logs[0].percent == 100
    assert r.has_web_history is False


@pytest.mark.parametrize(
    "seconds,text",
    [
        (0, "0 min"),
        (13, "moins d'1 min"),
        (60, "1 min"),
        (3900, "1 h 05 min"),
        (86340, "23 h 59 min"),
        (-5, "0 min"),
    ],
)
def test_humanize(seconds, text):
    assert humanize(seconds) == text


def test_duration_shape():
    assert duration(3900) == {"seconds": 3900, "text": "1 h 05 min"}


def test_sentinel_means_no_until_time():
    assert normalize_until("2017-01-01 00:00:00", PARIS) is None
    assert normalize_until("", PARIS) is None
    assert normalize_until("garbage", PARIS) is None
    got = normalize_until("2026-11-29 08:30:00", PARIS)
    assert got == datetime(2026, 11, 29, 8, 30, tzinfo=PARIS)


def test_portal_time_and_history_stamp():
    assert parse_portal_time("2026-11-28 17:23:02", PARIS).hour == 17
    assert parse_history_stamp("2026-11-28-17-23-02", PARIS).minute == 23
    assert parse_history_stamp("nope", PARIS) is None


def test_staleness():
    now = datetime(2026, 11, 28, 18, 0, tzinfo=PARIS)
    assert not is_stale(datetime(2026, 11, 28, 17, 0, tzinfo=PARIS), now)
    assert is_stale(datetime(2026, 11, 27, 17, 59, tzinfo=PARIS), now)
    assert is_stale(None, now)
