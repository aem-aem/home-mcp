from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from salfeld_mcp.errors import ValidationError
from salfeld_mcp.safety.validation import (
    validate_domain,
    validate_duration_minutes,
    validate_extension,
    validate_package,
    validate_until,
    validate_write_level,
)

PARIS = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 11, 28, 18, 0, tzinfo=PARIS)


@pytest.mark.parametrize("minutes", [0, 5, 10, 15, 30, 475, 480])
def test_extension_ok(minutes):
    assert validate_extension(minutes) == minutes


@pytest.mark.parametrize("bad", [-1, -5, 481, 485, 10_000, 1.5, "30", None, True])
def test_extension_rejected(bad):
    with pytest.raises(ValidationError):
        validate_extension(bad)


@pytest.mark.parametrize("bad", [1, 2, 3, 4, 6, 7, 11, 29, 31, 479])
def test_extension_must_be_a_multiple_of_five(bad):
    with pytest.raises(ValidationError, match="multiple de 5"):
        validate_extension(bad)


def test_generic_duration_helper_uses_the_same_step_for_app_limits():
    # Per-app limits are not a v1 tool, but the rule is shared by design: 5-minute steps.
    assert validate_duration_minutes(90, "limite", 1440) == 90
    for bad in (1, 7, 1441, -5):
        with pytest.raises(ValidationError):
            validate_duration_minutes(bad, "limite", 1440)


def test_until_naive_is_read_in_configured_timezone():
    got = validate_until("2026-11-28T20:30", NOW, PARIS)
    assert got == datetime(2026, 11, 28, 20, 30, tzinfo=PARIS)
    assert got.utcoffset() == timedelta(hours=1)


def test_until_accepts_space_separator():
    assert validate_until("2026-11-28 20:45", NOW, PARIS).minute == 45
    assert validate_until("2026-11-28 20:00:00", NOW, PARIS).hour == 20


@pytest.mark.parametrize("minute", [0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55])
def test_until_accepts_every_five_minutes(minute):
    assert validate_until(f"2026-11-28T20:{minute:02d}", NOW, PARIS).minute == minute


@pytest.mark.parametrize(
    "bad",
    ["2026-11-28T20:01", "2026-11-28T20:07", "2026-11-28T20:59", "2026-11-28 20:30:15"],
)
def test_until_must_be_a_multiple_of_five_minutes(bad):
    with pytest.raises(ValidationError, match="multiple de 5"):
        validate_until(bad, NOW, PARIS)


def test_until_step_is_checked_after_timezone_conversion():
    assert validate_until("2026-11-28T20:15:00+00:00", NOW, PARIS).minute == 15
    # a +05:30 offset keeps minutes on the 5-minute grid only if the local minute is
    assert validate_until("2026-11-28T23:45:00+05:30", NOW, PARIS).hour == 19
    with pytest.raises(ValidationError):
        validate_until("2026-11-28T23:47:00+05:30", NOW, PARIS)


def test_fifteen_minute_step_is_reserved_for_blocked_times():
    from salfeld_mcp.safety import validation

    assert validation.STEP_MINUTES == 5
    assert validation.BLOCKED_TIMES_STEP_MINUTES == 15


def test_until_converts_aware_values_to_configured_timezone():
    got = validate_until("2026-11-28T20:00:00+00:00", NOW, PARIS)
    assert got.hour == 21 and got.tzinfo == PARIS


def test_until_boundaries():
    validate_until("2026-12-05T17:55", NOW, PARIS)  # just under 7 days
    validate_until("2026-12-05T18:00", NOW, PARIS)  # exactly 7 days
    with pytest.raises(ValidationError, match="7 jours"):
        validate_until("2026-12-05T18:05", NOW, PARIS)
    with pytest.raises(ValidationError, match="futur"):
        validate_until("2026-11-28T18:00", NOW, PARIS)  # not strictly in the future
    with pytest.raises(ValidationError, match="futur"):
        validate_until("2026-11-27T10:00", NOW, PARIS)


@pytest.mark.parametrize("bad", ["", "   ", "demain", "2026-13-40T10:00", None, 5])
def test_until_rejects_garbage(bad):
    with pytest.raises(ValidationError):
        validate_until(bad, NOW, PARIS)


@pytest.mark.parametrize(
    "raw,host",
    [
        ("Example.org", "example.org"),
        ("  sub.example.co.uk. ", "sub.example.co.uk"),
        ("a-b.example.org", "a-b.example.org"),
    ],
)
def test_domain_ok(raw, host):
    assert validate_domain(raw) == host


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "localhost",
        "https://example.org",
        "example.org/path",
        "example.org:8080",
        "exa mple.org",
        "*.example.org",
        "-bad.example.org",
        "bad-.example.org",
        "exämple.org",
        "192.168.1.1",
        "a..b",
        "x" * 64 + ".org",
        None,
    ],
)
def test_domain_rejected(bad):
    with pytest.raises(ValidationError):
        validate_domain(bad)


def test_package():
    assert validate_package(" com.example.app ") == "com.example.app"
    for bad in ["", "app", "com..x", "1com.app", "com.app; rm", None]:
        with pytest.raises(ValidationError):
            validate_package(bad)


def test_write_levels_exclude_time_limit_and_group():
    assert validate_write_level(" Allowed_Plus ") == "allowed_plus"
    for bad in ["time_limit", "group", "bonus", "unknown", "", None]:
        with pytest.raises(ValidationError):
            validate_write_level(bad)
