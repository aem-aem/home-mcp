"""Portal paths and request-body builders. The ONLY place that contains portal paths.

See .kiro/specs/salfeld-mcp-server/api-notes.md for how each one was discovered.
Paths are relative to the API base URL (https://portal.salfeld.net/api/).
"""

from __future__ import annotations

from datetime import date, datetime
from urllib.parse import quote

PORTAL_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"

# --- session -------------------------------------------------------------------------------
LOGIN = "login"
LOGOUT = "login/logout"
MFA_STATUS = "login/mfa/status"

# --- devices and status (Android / "CB") ---------------------------------------------------
DEVICES = "service/devices"
STATUS_INFO = "cbsync/v2/statusinfo"
EXTENSION = "cbsync/allusers/extension"
SYNC_NOW = "action/SyncNowAsync"

# --- usage reports ---------------------------------------------------------------------------
USAGE_DATES = "cbusage/getlastusagedates"

# --- settings (device limit) ------------------------------------------------------------------
SETTINGS = "cbsettings"
LIMIT_KEYS = (
    "IsTimeLimitActiveDevice",
    "IsWeekDayLimitActiveDevice",
    "TimeLimitDayDevice",
    "TimeLimitWeekDevice",
    "TimeLimitMonthDevice",
    "TimeLimitMondayDevice",
    "TimeLimitTuesdayDevice",
    "TimeLimitWednesdayDevice",
    "TimeLimitThursdayDevice",
    "TimeLimitFridayDevice",
    "TimeLimitSaturdayDevice",
    "TimeLimitSundayDevice",
    "blockTimesDevice",
    "noExtensionInBlockTime",
    "noAppsInBlockTime",
)

# --- rules -----------------------------------------------------------------------------------
APP_LIST = "applist/cb"
ALLOWED_PLUS = "applist/cb-allowed"
WEB_LIST = "weblist"


def web_item(entry: str) -> str:
    return "weblist/cbitem/" + quote(entry, safe="")


# Defaults of a new entry in the web client (limits are inactive, so they have no effect).
_DEFAULT_WEEKDAY_LIMITS = {
    "timeLimitMonday": "01:30",
    "timeLimitTuesday": "01:30",
    "timeLimitWednesday": "01:30",
    "timeLimitThursday": "01:30",
    "timeLimitFriday": "02:00",
    "timeLimitSaturday": "02:00",
    "timeLimitSunday": "01:00",
}


def new_web_entry(domain: str, kind: int, opt_bonus_type: int) -> dict[str, object]:
    """One element of the POST weblist array for a NEW entry, as the web client builds it."""
    return {
        "entry": domain,
        "description": "",
        "installDate": "",
        "kind": kind,
        "optBonusType": opt_bonus_type,
        "isTimeLimitActive": False,
        "timeLimitDay": "02:30",
        "timeLimitWeek": "20:00",
        "timeLimitMonth": "80:00",
        "isWeekdayLimitActive": False,
        **_DEFAULT_WEEKDAY_LIMITS,
        "blockedTimesCB": "0" * 168,
        "optBlocktimes": False,
        "optBonusValue": "00:05|00:10",
    }


def changed_web_entry(
    current: dict[str, object], install_date: str | None, kind: int, opt_bonus_type: int
) -> dict[str, object]:
    """Element for an EXISTING entry: the object read from the portal with kind/option changed."""
    return {
        **current,
        "description": "",
        "installDate": install_date or "",
        "kind": kind,
        "optBonusType": opt_bonus_type,
    }


def app_item(entry: str) -> str:
    """Apps are identified by their displayed name (`entry`), not by their package name."""
    return "applist/cbitem/" + quote(entry, safe="")


def changed_app_entry(
    current: dict[str, object], install_date: str | None, kind: int, opt_bonus_type: int
) -> dict[str, object]:
    """Element for POST applist/cb: the object read from the portal with kind/option changed.

    The read object spells the date `InstallDate`; the client sends `installDate`.
    """
    base = {k: v for k, v in current.items() if k != "InstallDate"}
    return {
        **base,
        "installDate": install_date or str(current.get("InstallDate") or ""),
        "kind": kind,
        "optBonusType": opt_bonus_type,
    }


def portal_time(moment: datetime) -> str:
    return moment.strftime(PORTAL_TIME_FORMAT)


def login_body(email: str, password: str, now: datetime, language: str = "en") -> dict[str, str]:
    return {
        "browsertime": portal_time(now),
        "language": language,
        "username": email,
        "password": password,
    }


def logout_body(session_id: str) -> dict[str, str]:
    return {"session": session_id}


def status_body(now: datetime) -> dict[str, str]:
    return {"browsertime": portal_time(now)}


def extension_body(minutes: int) -> dict[str, int]:
    return {"extTime": minutes}


def until_body(action: int, until: datetime, allow_plus_apps: bool = False) -> dict[str, object]:
    """Body of POST cbsettings for "block until" (2) and "disable until" (1)."""
    return {
        "neverBlockAlwaysAllowed": allow_plus_apps,
        "untilAction": action,
        "untilDateTime": portal_time(until),
        "customBlockMsg": "",
    }


def cancel_until_body() -> dict[str, int]:
    """Body of POST cbsettings that lifts a block or a disable (the client spells it lowercase)."""
    return {"untilaction": 0}


def total_period(d_from: date, d_to: date) -> str:
    return f"cbusage/totaltimesperiod/{d_from.isoformat()}/{d_to.isoformat()}"


def usage_by_dates(d_from: date, d_to: date, n: int = 0) -> str:
    return f"cbusage/bydatesall/{d_from.isoformat()}/{d_to.isoformat()}/{n}"
