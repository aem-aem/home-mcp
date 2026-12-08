import pytest

from salfeld_mcp.errors import UnexpectedResponseError, ValidationError
from salfeld_mcp.portal.models import DeviceInfo
from salfeld_mcp.services.rules import RulesService

from .fakes import FakeClient, device

DEV = DeviceInfo.model_validate(device())

APPS = [
    {"entry": "Zeta Game", "details": "com.zeta.game", "installDate": "2026-11-10", "kind": 3},
    {"entry": "Alpha Learn", "details": "com.alpha.learn", "kind": 1, "optType": 2},
    {"entry": "Chrome", "details": "com.android.chrome", "kind": 0},
    {"entry": "Mystery", "details": "com.x.y", "kind": 999},
]
WEB = [
    {"entry": "antolin.de", "details": "", "installDate": "2026-11-28", "kind": 71},
    {"entry": "bad.example", "details": "", "kind": 5},
    {"entry": "videos.example", "details": "", "kind": 8},
]
PLUS = [
    {"entry": "Contacts", "details": "com.android.contacts", "optType": 3, "isWeb": False},
    {"entry": "Bonus App", "details": "com.bonus.app", "optType": 4, "isWeb": False},
    {"entry": "learn.example", "details": "", "optType": 3, "isWeb": True},
]


def svc():
    client = FakeClient(
        {
            ("GET", "applist/cb"): APPS,
            ("GET", "weblist"): WEB,
            ("GET", "applist/cb-allowed"): PLUS,
        }
    )
    return client, RulesService(client)


async def test_list_apps_maps_levels_and_sorts_by_name():
    _, rules = svc()
    out = await rules.list_apps(DEV)
    assert [r["name"] for r in out["items"]] == ["Alpha Learn", "Chrome", "Mystery", "Zeta Game"]
    by_name = {r["name"]: r for r in out["items"]}
    assert by_name["Alpha Learn"]["access_level"] == "allowed_plus"
    assert by_name["Alpha Learn"]["option"] == "always_allowed_stop_timer"
    assert by_name["Zeta Game"]["access_level"] == "blocked"
    assert by_name["Chrome"]["option"] is None
    assert out["total"] == 4 and out["truncated"] is False


async def test_unknown_kind_does_not_fail():
    _, rules = svc()
    out = await rules.list_apps(DEV, name_contains="myst")
    item = out["items"][0]
    assert item["access_level"] == "unknown"
    assert item["kind_code"] == 999 and item["kind_name"] == "unknown"


async def test_filters_by_level_and_text():
    _, rules = svc()
    assert [r["name"] for r in (await rules.list_apps(DEV, "blocked"))["items"]] == ["Zeta Game"]
    out = await rules.list_apps(DEV, name_contains="ANDROID")  # matches package, case-insensitive
    assert [r["name"] for r in out["items"]] == ["Chrome"]


async def test_invalid_level_is_a_validation_error_before_any_call():
    client, rules = svc()
    with pytest.raises(ValidationError) as exc:
        await rules.list_apps(DEV, "forbidden")
    assert "allowed_plus" in str(exc.value)
    assert client.calls == []


async def test_limit_truncates_with_flag():
    _, rules = svc()
    out = await rules.list_apps(DEV, limit=2)
    assert len(out["items"]) == 2 and out["total"] == 4 and out["truncated"] is True


async def test_web_list_levels():
    _, rules = svc()
    out = await rules.list_web_list(DEV)
    levels = {r["name"]: r["access_level"] for r in out["items"]}
    assert levels == {
        "antolin.de": "allowed",
        "bad.example": "blocked",
        "videos.example": "time_limit",
    }
    assert all(r["id"] is None for r in out["items"])


async def test_allowed_plus_mixes_apps_and_websites():
    _, rules = svc()
    out = await rules.list_allowed_plus(DEV)
    assert out["total"] == 3
    kinds = {r["name"]: (r["type"], r["option"]) for r in out["items"]}
    assert kinds["Contacts"] == ("app", "always_allowed")
    assert kinds["Bonus App"] == ("app", "always_allowed_bonus")
    assert kinds["learn.example"] == ("website", "always_allowed")


async def test_bad_entry_names_endpoint_and_index():
    client = FakeClient({("GET", "applist/cb"): [{"entry": "ok", "kind": 0}, {"details": "x"}]})
    with pytest.raises(UnexpectedResponseError) as exc:
        await RulesService(client).list_apps(DEV)
    assert exc.value.endpoint == "applist/cb"
    assert exc.value.field.startswith("[1].")
