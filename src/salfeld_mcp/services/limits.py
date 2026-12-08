"""Device limit configuration: daily/weekly/monthly limits, weekday limits, blocked times."""

from __future__ import annotations

import re
from typing import Any

from ..errors import UnexpectedResponseError
from ..format import duration
from ..portal import endpoints
from ..portal.client import PortalClient
from ..portal.models import DeviceInfo

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

# Blocked-times string: 168 chars = 7 days x 24 hours, one char per hour. Each char encodes
# the four quarter-hours of that hour (1 = blocked). The alphabet is the portal's own: it is
# hexadecimal of (bits + 1), except 0 -> "0" and 15 -> "1". Taken from the web client's
# timetable component. The string starts on SUNDAY (the client maps index y to (y + 6) % 7 of
# a Monday-first table). Verified on the test account: with every Monday fully blocked, only
# the second 24-char block is non-zero (all "1").
_CHAR_TO_BITS = {
    "0": 0,
    "2": 1,
    "3": 2,
    "4": 3,
    "5": 4,
    "6": 5,
    "7": 6,
    "8": 7,
    "9": 8,
    "A": 9,
    "B": 10,
    "C": 11,
    "D": 12,
    "E": 13,
    "F": 14,
    "1": 15,
}
_STRING_DAY_ORDER = ("sunday", *WEEKDAYS[:6])
BLOCK_TIMES_LENGTH = 168
_HHMM = re.compile(r"^(\d{1,3}):([0-5]\d)$")


def parse_hhmm(raw: Any) -> int | None:
    """Portal limits look like "02:00" or "80:00" (hours can exceed 24). Returns seconds."""
    if not isinstance(raw, str):
        return None
    match = _HHMM.match(raw.strip())
    if not match:
        return None
    return int(match.group(1)) * 3600 + int(match.group(2)) * 60


def decode_block_times(encoded: str) -> dict[str, list[dict[str, str]]]:
    """Return blocked intervals per weekday, merged, as {"from": "HH:MM", "to": "HH:MM"}."""
    if len(encoded) != BLOCK_TIMES_LENGTH or any(c not in _CHAR_TO_BITS for c in encoded.upper()):
        raise ValueError("unexpected blocked-times string")
    text = encoded.upper()
    result: dict[str, list[dict[str, str]]] = {day: [] for day in WEEKDAYS}
    for day_index, day in enumerate(_STRING_DAY_ORDER):
        quarters: list[int] = []
        for hour in range(24):
            bits = _CHAR_TO_BITS[text[24 * day_index + hour]]
            quarters.extend((bits >> shift) & 1 for shift in (3, 2, 1, 0))
        start: int | None = None
        for q in range(97):  # sentinel at 96 closes a trailing interval
            blocked = q < 96 and quarters[q] == 1
            if blocked and start is None:
                start = q
            elif not blocked and start is not None:
                result[day].append({"from": _clock(start), "to": _clock(q)})
                start = None
    return result


def _clock(quarter: int) -> str:
    minutes = quarter * 15
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


class LimitsService:
    def __init__(self, client: PortalClient) -> None:
        self._client = client

    async def get_limits(self, device: DeviceInfo) -> dict[str, Any]:
        data = await self._client.get(
            endpoints.SETTINGS,
            device_id=device.device_id,
            params={"key": list(endpoints.LIMIT_KEYS)},
        )
        if not isinstance(data, dict):
            raise UnexpectedResponseError(endpoints.SETTINGS, "objet JSON")
        for required in ("IsTimeLimitActiveDevice", "TimeLimitDayDevice"):
            if required not in data:
                raise UnexpectedResponseError(endpoints.SETTINGS, required)

        def limit(key: str) -> dict[str, Any] | None:
            seconds = parse_hhmm(data.get(key))
            return duration(seconds) if seconds is not None else None

        blocked: dict[str, list[dict[str, str]]] = {}
        raw_blocks = data.get("blockTimesDevice")
        if isinstance(raw_blocks, str):
            try:
                blocked = {k: v for k, v in decode_block_times(raw_blocks).items() if v}
            except ValueError:
                raise UnexpectedResponseError(endpoints.SETTINGS, "blockTimesDevice") from None

        out: dict[str, Any] = {
            "device": device.device_name,
            # The switch of the duration limits (day / week / month). Blocked times below are a
            # separate setting and are NOT gated by it (confirmed on the real phone).
            "time_limits_active": bool(data["IsTimeLimitActiveDevice"]),
            "weekday_limits_active": bool(data.get("IsWeekDayLimitActiveDevice")),
            "daily": limit("TimeLimitDayDevice"),
            "weekly": limit("TimeLimitWeekDevice"),
            "monthly": limit("TimeLimitMonthDevice"),
            "per_weekday": {day: limit(f"TimeLimit{day.capitalize()}Device") for day in WEEKDAYS},
            "blocked_times": blocked,
            "options": {
                "no_extension_in_blocked_time": bool(data.get("noExtensionInBlockTime")),
                "no_apps_in_blocked_time": bool(data.get("noAppsInBlockTime")),
            },
        }
        if not out["time_limits_active"]:
            out["note"] = (
                "Les limites de durée (jour, semaine, mois) sont désactivées : leurs valeurs sont "
                "enregistrées mais ne s'appliquent pas. Cela ne concerne pas les plages bloquées, "
                "qui sont un réglage séparé."
            )
        return out
