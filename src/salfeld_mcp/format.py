"""Human-readable durations, portal time parsing, sentinel handling."""

from __future__ import annotations

from datetime import datetime, timedelta, tzinfo
from typing import TypedDict

from .portal.endpoints import PORTAL_TIME_FORMAT

# The portal stores "no until-time" as this date.
NO_UNTIL_SENTINEL_YEAR = 2017
STALE_AFTER = timedelta(hours=24)


class Duration(TypedDict):
    seconds: int
    text: str


def humanize(seconds: int) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return "moins d'1 min" if seconds else "0 min"
    hours, rest = divmod(seconds, 3600)
    minutes = rest // 60
    if hours == 0:
        return f"{minutes} min"
    return f"{hours} h {minutes:02d} min"


def duration(seconds: int) -> Duration:
    seconds = max(0, int(seconds))
    return {"seconds": seconds, "text": humanize(seconds)}


def parse_portal_time(raw: str | None, tz: tzinfo) -> datetime | None:
    """Portal timestamps are naive local times ("YYYY-MM-DD HH:mm:ss")."""
    if not raw:
        return None
    try:
        return datetime.strptime(raw, PORTAL_TIME_FORMAT).replace(tzinfo=tz)
    except ValueError:
        return None


def normalize_until(raw: str | None, tz: tzinfo) -> datetime | None:
    """Return the until-time, or None when the portal sends its 2017 'unset' sentinel."""
    parsed = parse_portal_time(raw, tz)
    if parsed is None or parsed.year <= NO_UNTIL_SENTINEL_YEAR:
        return None
    return parsed


def parse_history_stamp(raw: str | None, tz: tzinfo) -> datetime | None:
    """`lastHistory` in the device list looks like 2026-11-28-17-23-02."""
    if not raw:
        return None
    try:
        return datetime.strptime(raw, "%Y-%m-%d-%H-%M-%S").replace(tzinfo=tz)
    except ValueError:
        return None


def is_stale(last_sync: datetime | None, now: datetime) -> bool:
    """True when the last sync is unknown or older than 24 hours."""
    if last_sync is None:
        return True
    return now - last_sync > STALE_AFTER
