"""Input validation. Runs before any portal call."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, tzinfo

from ..errors import ValidationError

MAX_RANGE_DAYS = 31
DEFAULT_LIMIT = 100
MAX_LIMIT = 500


def parse_iso_date(value: str, name: str) -> date:
    try:
        return date.fromisoformat(value.strip())
    except (ValueError, AttributeError):
        raise ValidationError(
            f"{name} doit être une date ISO AAAA-MM-JJ (reçu : {value!r})"
        ) from None


def parse_date_range(date_from: str, date_to: str) -> tuple[date, date]:
    start = parse_iso_date(date_from, "from")
    end = parse_iso_date(date_to, "to")
    if start > end:
        raise ValidationError("from doit être antérieur ou égal à to")
    if end - start > timedelta(days=MAX_RANGE_DAYS - 1):
        raise ValidationError(f"Plage trop longue : {MAX_RANGE_DAYS} jours au maximum par appel")
    return start, end


def clamp_limit(limit: int | None) -> int:
    if limit is None:
        return DEFAULT_LIMIT
    if limit < 1:
        raise ValidationError("limit doit être au moins 1")
    return min(limit, MAX_LIMIT)


# --- write-tool inputs ---------------------------------------------------------------------

# Design rule: everything the user can set moves in 5-minute steps (extensions, per-app
# limits, until-times), EXCEPT the "Blocked Times" of the device limit, which move in
# 15-minute steps (the portal stores them per quarter hour).
STEP_MINUTES = 5
BLOCKED_TIMES_STEP_MINUTES = 15  # used by the blocked-times writer, not part of v1
MAX_EXTENSION_MINUTES = 480
MAX_UNTIL_DAYS = 7
WRITABLE_ACCESS_LEVELS = ("allowed", "allowed_plus", "blocked")

_HOST_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_PACKAGE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$")


def validate_duration_minutes(value: object, name: str, maximum: int) -> int:
    """A duration in whole minutes, 0..maximum, in steps of 5."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{name} doit être un nombre entier de minutes")
    if not 0 <= value <= maximum:
        raise ValidationError(f"{name} doit être compris entre 0 et {maximum}")
    if value % STEP_MINUTES:
        raise ValidationError(
            f"{name} doit être un multiple de {STEP_MINUTES} minutes "
            f"(0, 5, 10, 15...), reçu : {value}"
        )
    return value


def validate_extension(minutes: object) -> int:
    """Today's extension: 0..480 minutes in steps of 5. 0 removes it."""
    return validate_duration_minutes(minutes, "minutes", MAX_EXTENSION_MINUTES)


def validate_until(raw: str, now: datetime, tz: tzinfo) -> datetime:
    """Parse an until-time. Naive values are read in `tz`. Must be in the future, <= 7 days."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValidationError("until est obligatoire (ex. 2026-11-29T08:30)")
    text = raw.strip().replace(" ", "T", 1) if "T" not in raw else raw.strip()
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValidationError(
            f"until doit être une date et heure ISO, ex. 2026-11-29T08:30 (reçu : {raw!r})"
        ) from None
    parsed = parsed.replace(tzinfo=tz) if parsed.tzinfo is None else parsed.astimezone(tz)
    parsed = parsed.replace(microsecond=0)
    if parsed.second or parsed.minute % STEP_MINUTES:
        raise ValidationError(
            f"until doit tomber sur un multiple de {STEP_MINUTES} minutes "
            f"(minutes : 00, 05, 10, 15...), reçu : {parsed.strftime('%H:%M:%S')}"
        )
    if parsed <= now:
        raise ValidationError("until doit être dans le futur")
    if parsed > now + timedelta(days=MAX_UNTIL_DAYS):
        raise ValidationError(f"until ne peut pas dépasser {MAX_UNTIL_DAYS} jours à l'avance")
    return parsed


def validate_domain(raw: str) -> str:
    """A bare host name such as example.org: no scheme, path, port, spaces or wildcards."""
    if not isinstance(raw, str):
        raise ValidationError("domain doit être un nom d'hôte")
    host = raw.strip().lower().rstrip(".")
    if not host or len(host) > 253 or not host.isascii():
        raise ValidationError("domain doit être un nom d'hôte ASCII valide (ex. example.org)")
    labels = host.split(".")
    if len(labels) < 2 or not all(_HOST_LABEL.match(label) for label in labels):
        raise ValidationError(
            "domain doit être un nom d'hôte valide sans schéma, chemin ni port (ex. example.org)"
        )
    if labels[-1].isdigit():
        raise ValidationError("domain ne peut pas être une adresse IP")
    return host


def validate_package(raw: str) -> str:
    if not isinstance(raw, str) or not _PACKAGE.match(raw.strip()) or len(raw) > 255:
        raise ValidationError("package doit être un nom de paquet Android (ex. com.example.app)")
    return raw.strip()


def validate_write_level(raw: str) -> str:
    key = raw.strip().lower() if isinstance(raw, str) else ""
    if key not in WRITABLE_ACCESS_LEVELS:
        allowed = ", ".join(WRITABLE_ACCESS_LEVELS)
        raise ValidationError(f"access_level doit valoir l'une de ces valeurs : {allowed}")
    return key
