import pytest

from salfeld_mcp.errors import UnexpectedResponseError
from salfeld_mcp.portal.models import DeviceInfo
from salfeld_mcp.services.limits import (
    _CHAR_TO_BITS,
    BLOCK_TIMES_LENGTH,
    LimitsService,
    decode_block_times,
    parse_hhmm,
)

from .fakes import FakeClient, device

DEV = DeviceInfo.model_validate(device())
BITS_TO_CHAR = {bits: char for char, bits in _CHAR_TO_BITS.items()}
EMPTY = "0" * BLOCK_TIMES_LENGTH

SETTINGS = {
    "IsTimeLimitActiveDevice": False,
    "IsWeekDayLimitActiveDevice": False,
    "TimeLimitDayDevice": "02:00",
    "TimeLimitWeekDevice": "20:00",
    "TimeLimitMonthDevice": "80:00",
    "TimeLimitMondayDevice": "01:30",
    "TimeLimitTuesdayDevice": "01:30",
    "TimeLimitWednesdayDevice": "01:30",
    "TimeLimitThursdayDevice": "01:30",
    "TimeLimitFridayDevice": "02:00",
    "TimeLimitSaturdayDevice": "02:00",
    "TimeLimitSundayDevice": "01:30",
    "blockTimesDevice": EMPTY,
    "noExtensionInBlockTime": False,
    "noAppsInBlockTime": False,
}


def encode(blocked_quarters_by_string_day: dict[int, list[int]]) -> str:
    """Test helper: build an encoded string from {string_day_index: [blocked quarter idx]}."""
    chars = []
    for day in range(7):
        blocked = set(blocked_quarters_by_string_day.get(day, []))
        for hour in range(24):
            bits = 0
            for quarter in range(4):
                bits = (bits << 1) | (1 if hour * 4 + quarter in blocked else 0)
            chars.append(BITS_TO_CHAR[bits])
    return "".join(chars)


@pytest.mark.parametrize(
    "raw,seconds",
    [("02:00", 7200), ("01:30", 5400), ("80:00", 288000), ("00:00", 0), ("1:05", 3900)],
)
def test_parse_hhmm(raw, seconds):
    assert parse_hhmm(raw) == seconds


@pytest.mark.parametrize("raw", [None, "", "2h", "02:75", 120])
def test_parse_hhmm_rejects_garbage(raw):
    assert parse_hhmm(raw) is None


def test_alphabet_covers_all_sixteen_patterns_once():
    assert sorted(_CHAR_TO_BITS.values()) == list(range(16))


def test_no_blocked_times():
    assert all(v == [] for v in decode_block_times(EMPTY).values())


def test_decodes_intervals_and_merges_quarters():
    # string day 1 = monday (string starts on sunday): 08:00-09:30 blocked
    quarters = list(range(8 * 4, 9 * 4 + 2))
    out = decode_block_times(encode({1: quarters}))
    assert out["monday"] == [{"from": "08:00", "to": "09:30"}]
    assert out["sunday"] == [] and out["tuesday"] == []


def test_every_monday_all_day_as_seen_on_the_test_account():
    # Real value read from the portal: only the 2nd block of 24 chars is set, all "1".
    real = "0" * 24 + "1" * 24 + "0" * 120
    out = decode_block_times(real)
    assert out["monday"] == [{"from": "00:00", "to": "24:00"}]
    assert all(v == [] for day, v in out.items() if day != "monday")


def test_string_starts_on_sunday_and_ends_on_saturday():
    out = decode_block_times(encode({0: [0], 6: [95]}))
    assert out["sunday"] == [{"from": "00:00", "to": "00:15"}]
    assert out["saturday"] == [{"from": "23:45", "to": "24:00"}]


def test_two_separate_intervals_in_one_day():
    out = decode_block_times(encode({3: [0, 1, 2, 3, 80, 81]}))
    assert out["wednesday"] == [
        {"from": "00:00", "to": "01:00"},
        {"from": "20:00", "to": "20:30"},
    ]


@pytest.mark.parametrize("bad", ["", "0" * 167, "Z" * 168])
def test_decode_rejects_bad_strings(bad):
    with pytest.raises(ValueError):
        decode_block_times(bad)


async def test_duration_limits_inactive_with_a_note_that_spares_blocked_times():
    client = FakeClient({("GET", "cbsettings"): SETTINGS})
    out = await LimitsService(client).get_limits(DEV)
    assert out["time_limits_active"] is False
    assert "limit_active" not in out  # the old, misleading name is gone
    assert "limites de durée" in out["note"]
    assert "ne concerne pas les plages bloquées" in out["note"]
    assert out["daily"] == {"seconds": 7200, "text": "2 h 00 min"}
    assert out["weekly"]["seconds"] == 72000
    assert out["monthly"]["seconds"] == 288000
    assert out["per_weekday"]["monday"]["seconds"] == 5400
    assert out["per_weekday"]["friday"]["seconds"] == 7200
    assert out["blocked_times"] == {}
    assert "blocked_times_note" not in out
    call = client.calls[0]
    assert call[3] == "dev-1"


async def test_limits_with_blocked_times():
    raw = {**SETTINGS, "IsTimeLimitActiveDevice": True, "blockTimesDevice": encode({1: [32, 33]})}
    out = await LimitsService(FakeClient({("GET", "cbsettings"): raw})).get_limits(DEV)
    assert out["time_limits_active"] is True
    assert "note" not in out
    assert out["blocked_times"] == {"monday": [{"from": "08:00", "to": "08:30"}]}
    assert "blocked_times_note" not in out


async def test_missing_required_key_is_named():
    raw = {k: v for k, v in SETTINGS.items() if k != "TimeLimitDayDevice"}
    with pytest.raises(UnexpectedResponseError) as exc:
        await LimitsService(FakeClient({("GET", "cbsettings"): raw})).get_limits(DEV)
    assert exc.value.field == "TimeLimitDayDevice"


async def test_corrupt_block_times_is_unexpected():
    raw = {**SETTINGS, "blockTimesDevice": "xyz"}
    with pytest.raises(UnexpectedResponseError) as exc:
        await LimitsService(FakeClient({("GET", "cbsettings"): raw})).get_limits(DEV)
    assert exc.value.field == "blockTimesDevice"


async def test_blocked_times_are_reported_whatever_the_duration_switch():
    """Seen on the real phone: duration limits off, a Monday blocked all day, and it blocked."""
    from .test_limits import encode

    raw = {**SETTINGS, "IsTimeLimitActiveDevice": False, "blockTimesDevice": encode({1: range(96)})}
    out = await LimitsService(FakeClient({("GET", "cbsettings"): raw})).get_limits(DEV)
    assert out["time_limits_active"] is False
    assert out["blocked_times"] == {"monday": [{"from": "00:00", "to": "24:00"}]}
    assert "désactivée" not in out["note"].replace("sont désactivées", "")  # no blanket claim
    assert "plages bloquées" in out["note"]
