"""Numeric portal codes -> readable names. Unknown codes never fail: they map to UNKNOWN."""

from __future__ import annotations

from enum import StrEnum


class RestrictionState(StrEnum):
    NONE = "none"
    DISABLED = "disabled"  # Child Control switched off until a time (unconfirmed code, see notes)
    BLOCKED = "blocked"  # device blocked until a time
    UNKNOWN = "unknown"


# untilAction values. Read from the web client: its "Off until" button sends 1 and its
# "Block until" button sends 2; the "undo" request sends 0. The raw code is always reported
# next to the state so a wrong reading would be visible.
UNTIL_NONE = 0
UNTIL_DISABLE = 1
UNTIL_BLOCK = 2

_UNTIL_ACTION = {
    0: RestrictionState.NONE,
    1: RestrictionState.DISABLED,
    2: RestrictionState.BLOCKED,
}


def restriction_state(code: int) -> RestrictionState:
    return _UNTIL_ACTION.get(code, RestrictionState.UNKNOWN)


class AccessLevel(StrEnum):
    ALLOWED = "allowed"
    ALLOWED_PLUS = "allowed_plus"
    TIME_LIMIT = "time_limit"
    BLOCKED = "blocked"
    GROUP = "group"
    BONUS = "bonus"
    UNKNOWN = "unknown"


# `kind` values of applist/cb and weblist entries. Source: enum in the portal web client
# (names kept in KIND_NAMES so the raw meaning is always visible). Codes 4 and 9/10 are
# Windows-only groups but are mapped anyway so a mixed account never fails.
_KIND_NAMES = {
    0: "AllowedBasic",
    1: "AllowedOptions",
    2: "Timelimited",
    3: "Blocked",
    4: "GroupSystem",
    5: "BlockedDomain",
    6: "BlockedKw",
    7: "AllowedDomainOptions",
    8: "TimelimitedDomain",
    9: "GroupWinapps",
    10: "GroupInternet",
    11: "CustomGroup1",
    12: "CustomGroup2",
    13: "CustomGroup3",
    14: "CustomGroup4",
    15: "CustomGroup5",
    25: "BonusInternet",
    26: "Bonus",
    71: "AllowedDomainBasic",
}

_KIND_LEVEL = {
    0: AccessLevel.ALLOWED,
    71: AccessLevel.ALLOWED,
    1: AccessLevel.ALLOWED_PLUS,
    7: AccessLevel.ALLOWED_PLUS,
    2: AccessLevel.TIME_LIMIT,
    8: AccessLevel.TIME_LIMIT,
    3: AccessLevel.BLOCKED,
    5: AccessLevel.BLOCKED,
    6: AccessLevel.BLOCKED,
    4: AccessLevel.GROUP,
    9: AccessLevel.GROUP,
    10: AccessLevel.GROUP,
    11: AccessLevel.GROUP,
    12: AccessLevel.GROUP,
    13: AccessLevel.GROUP,
    14: AccessLevel.GROUP,
    15: AccessLevel.GROUP,
    25: AccessLevel.BONUS,
    26: AccessLevel.BONUS,
}


def access_level(kind: int) -> AccessLevel:
    return _KIND_LEVEL.get(kind, AccessLevel.UNKNOWN)


def kind_name(kind: int) -> str:
    return _KIND_NAMES.get(kind, "unknown")


# `optType` as sent by the API (NOT the web client's internal enum, whose numbers differ):
# the client converts 3 <-> "always allowed", 2 <-> "stop timer", 4 <-> "bonus", -5 <-> "block
# extension" with two small mapping functions. Verified against the account's real data
# (Contacts and Phone are optType 3 = "always allowed").
_OPT_TYPE = {
    0: "none",
    3: "always_allowed",
    2: "always_allowed_stop_timer",
    4: "always_allowed_bonus",
    -5: "block_extension",
}


def opt_type_name(code: int) -> str:
    return _OPT_TYPE.get(code, "unknown")


# `Kind` of rows in the usage report (cbusage/bydatesall).
LOG_KIND_APP = 4
LOG_KIND_WEB = (15, 22)
LOG_KIND_TOTAL_LOCAL = 98  # row named "totallocal": the device total, not an app


# Writable access levels for a web-list entry -> (kind, optBonusType as sent to the API).
# 71 AllowedDomainBasic, 7 AllowedDomainOptions (with option 3 = "always allowed"),
# 5 BlockedDomain. Time limits and groups are not writable in v1.
WEB_WRITE_LEVELS: dict[str, tuple[int, int]] = {
    "allowed": (71, 0),
    "allowed_plus": (7, 3),
    "blocked": (5, 0),
}


# Writable access levels for an APP -> (kind, optBonusType): 0 AllowedBasic, 1 AllowedOptions
# (with option 3 = "always allowed"), 3 Blocked.
APP_WRITE_LEVELS: dict[str, tuple[int, int]] = {
    "allowed": (0, 0),
    "allowed_plus": (1, 3),
    "blocked": (3, 0),
}
ALLOWED_PLUS_KINDS = (1, 7)  # app and web "AllowedOptions"
# Child Control itself: never writable (blocking it would only lock the family out).
PROTECTED_PACKAGES = ("com.salfeld.cb3",)
