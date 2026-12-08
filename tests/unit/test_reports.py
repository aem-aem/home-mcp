from datetime import date
from zoneinfo import ZoneInfo

import pytest

from salfeld_mcp.errors import UnexpectedResponseError, ValidationError
from salfeld_mcp.portal.codes import AccessLevel, access_level, kind_name, opt_type_name
from salfeld_mcp.portal.models import DeviceInfo
from salfeld_mcp.safety.validation import clamp_limit, parse_date_range
from salfeld_mcp.services.reports import ReportService

from .fakes import FakeClient, device

PARIS = ZoneInfo("Europe/Paris")
DEV = DeviceInfo.model_validate(device())

REPORT = {
    "logs": [
        {
            "Kind": 4,
            "Entry": "Child Control",
            "pkgName": "com.salfeld.cb3",
            "listKind": 1,
            "Period": "<1 min",
            "percent": 60,
            "optBonusType": 0,
        },
        {
            "Kind": 4,
            "Entry": "Chrome",
            "pkgName": "com.android.chrome",
            "Period": "5 min",
            "percent": 40,
        },
        {"Kind": 15, "Entry": "example.org", "Period": "2 min", "percent": 10},
        {"Kind": 2, "Entry": "2026-11-28", "Period": "7 min", "percent": 100},
        {"Kind": 98, "Entry": "totallocal", "Period": "7 min", "percent": 100},
    ],
    "history": [{"Entry": f"e{i}"} for i in range(5)],
    "hasProgramHistory": True,
    "hasBlockedHistory": False,
    "noData": False,
}


def reports(routes):
    client = FakeClient(routes)
    return client, ReportService(client)


# --- validation --------------------------------------------------------------------------


def test_valid_range():
    assert parse_date_range("2026-11-01", "2026-11-28") == (date(2026, 11, 1), date(2026, 11, 28))


@pytest.mark.parametrize(
    "a,b",
    [
        ("2026-11-28", "2026-11-01"),
        ("2026-13-01", "2026-11-01"),
        ("yesterday", "2026-11-01"),
        ("2026-10-01", "2026-11-28"),
    ],
)
def test_invalid_ranges(a, b):
    with pytest.raises(ValidationError):
        parse_date_range(a, b)


def test_31_days_inclusive_is_allowed_and_32_is_not():
    parse_date_range("2026-10-01", "2026-10-31")
    with pytest.raises(ValidationError):
        parse_date_range("2026-10-01", "2026-11-01")


def test_limit_clamping():
    assert clamp_limit(None) == 100
    assert clamp_limit(9999) == 500
    with pytest.raises(ValidationError):
        clamp_limit(0)


# --- codes -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kind,level",
    [
        (0, AccessLevel.ALLOWED),
        (71, AccessLevel.ALLOWED),
        (1, AccessLevel.ALLOWED_PLUS),
        (7, AccessLevel.ALLOWED_PLUS),
        (2, AccessLevel.TIME_LIMIT),
        (8, AccessLevel.TIME_LIMIT),
        (3, AccessLevel.BLOCKED),
        (5, AccessLevel.BLOCKED),
        (11, AccessLevel.GROUP),
        (26, AccessLevel.BONUS),
        (999, AccessLevel.UNKNOWN),
    ],
)
def test_access_levels(kind, level):
    assert access_level(kind) is level


def test_names_and_unknowns():
    assert kind_name(71) == "AllowedDomainBasic"
    assert kind_name(999) == "unknown"
    assert opt_type_name(0) == "none"
    assert opt_type_name(2) == "always_allowed_stop_timer"
    assert opt_type_name(3) == "always_allowed"  # the API value, not the client's internal 1
    assert opt_type_name(4) == "always_allowed_bonus"
    assert opt_type_name(-5) == "block_extension"
    assert opt_type_name(1) == "unknown"  # not an API value
    assert opt_type_name(42) == "unknown"


# --- service -----------------------------------------------------------------------------


async def test_totals():
    client, svc = reports(
        {("GET", "cbusage/totaltimesperiod/2026-11-28/2026-11-28"): {"totalDevice": 3900}}
    )
    out = await svc.totals(DEV, date(2026, 11, 28), date(2026, 11, 28))
    assert out["total_device"] == {"seconds": 3900, "text": "1 h 05 min"}
    assert out["total_roaming"] is None
    assert client.calls[0][3] == "dev-1"


async def test_usage_dates_sorted_newest_first():
    dates = ["2026-11-26", "2026-11-28", "2026-11-27"]
    _, svc = reports({("GET", "cbusage/getlastusagedates"): dates})
    out = await svc.usage_dates(DEV)
    assert out["dates"] == ["2026-11-28", "2026-11-27", "2026-11-26"]
    assert out["count"] == 3


async def test_usage_dates_null_is_empty():
    _, svc = reports({("GET", "cbusage/getlastusagedates"): None})
    assert (await svc.usage_dates(DEV))["dates"] == []


PATH = "cbusage/bydatesall/2026-11-28/2026-11-28/500"


async def test_app_usage_splits_rows():
    client, svc = reports({("GET", PATH): REPORT})
    out = await svc.app_usage(DEV, date(2026, 11, 28), date(2026, 11, 28))
    assert [a["name"] for a in out["apps"]] == ["Child Control", "Chrome"]
    assert out["apps"][1]["package"] == "com.android.chrome"
    assert [w["name"] for w in out["websites"]] == ["example.org"]
    assert out["daily_totals"] == [{"date": "2026-11-28", "time": "7 min"}]
    assert out["other"] == []  # the "totallocal" row (kind 98) is not reported as an app
    assert out["apps"][0]["relative_to_top_percent"] == 60
    assert "share_percent" not in out["apps"][0]
    assert out["truncated"] is False
    assert client.calls[0][1] == PATH


async def test_app_usage_truncates_with_flag():
    _, svc = reports({("GET", PATH): REPORT})
    out = await svc.app_usage(DEV, date(2026, 11, 28), date(2026, 11, 28), limit=1)
    assert len(out["apps"]) == 1
    assert out["truncated"] is True


async def test_activity_history_reports_availability_and_truncation():
    _, svc = reports({("GET", PATH): REPORT})
    out = await svc.activity_history(DEV, date(2026, 11, 28), date(2026, 11, 28), limit=2)
    assert out["available"] == {"apps": True, "websites": False, "blocked": False, "portal": False}
    assert len(out["entries"]) == 2
    assert out["total_entries"] == 5
    assert out["truncated"] is True


async def test_report_without_logs_is_unexpected():
    _, svc = reports({("GET", PATH): {"history": []}})
    with pytest.raises(UnexpectedResponseError) as exc:
        await svc.app_usage(DEV, date(2026, 11, 28), date(2026, 11, 28))
    assert exc.value.field == "logs"
