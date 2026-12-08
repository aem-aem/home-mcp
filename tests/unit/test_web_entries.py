import json

import httpx
import pytest
import respx

from salfeld_mcp.context import AppContext
from salfeld_mcp.portal.client import PortalClient
from salfeld_mcp.server import build_server

from .conftest import BASE_URL, SESSION
from .fakes import device

DEFAULT_ITEM = {
    "id": 19,
    "entry": "antolin.de",
    "kind": 71,
    "applicationID": 0,
    "isTimeLimitActive": False,
    "timeLimitDay": "02:30",
    "timeLimitWeek": "20:00",
    "timeLimitMonth": "90:00",
    "isWeekdayLimitActive": False,
    "blockedTimesCB": "0" * 168,
    "isOptCountOnlyForeground": False,
    "isDeleted": False,
    "blocktype": 0,
    "optBonusType": 0,
    "optBonusValue": "00:05|00:10",
    "optBlocktimes": False,
}


class FakePortal:
    """A web list the way the real portal behaves: list, item read, array POST, body DELETE."""

    def __init__(self, entries=None, apply_effect=True, delete_error=None):
        self.items = {e["entry"]: dict(e) for e in (entries or [])}
        self.apply_effect = apply_effect
        self.delete_error = delete_error
        self.posts: list[list[dict]] = []
        self.deletes: list[list[str]] = []
        self.calls: list[tuple] = []

    async def get(self, path, *, device_id=None, params=None, expect_json=True):
        self.calls.append(("GET", path))
        if path == "service/devices":
            return [device()]
        if path == "weblist":
            return [
                {
                    "entry": i["entry"],
                    "details": "",
                    "installDate": "2026-11-28",
                    "kind": i["kind"],
                    "optType": i.get("optBonusType", 0),
                }
                for i in self.items.values()
            ]
        if path.startswith("weblist/cbitem/"):
            name = path.removeprefix("weblist/cbitem/").replace("%2F", "/")
            return dict(self.items[name])
        raise AssertionError(f"unexpected GET {path}")

    async def post(self, path, body, *, device_id=None, expect_json=True):
        assert path == "weblist" and device_id == "dev-1" and isinstance(body, list)
        assert expect_json is False
        self.posts.append(body)
        if self.apply_effect:
            for item in body:
                self.items[item["entry"]] = {**self.items.get(item["entry"], {}), **item}

    async def delete(self, path, body, *, device_id=None, expect_json=True):
        assert path == "weblist" and device_id == "dev-1" and isinstance(body, list)
        if self.delete_error:
            raise self.delete_error
        self.deletes.append(body)
        if self.apply_effect:
            for name in body:
                self.items.pop(name, None)

    async def aclose(self):
        pass


SLEPT: list[float] = []


async def fake_sleep(seconds):
    SLEPT.append(seconds)


def setup(settings, portal):
    SLEPT.clear()
    app = AppContext.create(settings, client=portal, sleep=fake_sleep)
    return build_server(settings, app), settings.audit_log


async def call(server, tool, **args):
    r = await server.call_tool(tool, args)
    return json.loads(r.content[0].text)


def audit(path):
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


# --- set_web_entry: preview ---------------------------------------------------------------------


async def test_preview_for_a_new_entry_writes_nothing(settings):
    portal = FakePortal([DEFAULT_ITEM])
    server, log = setup(settings, portal)
    out = await call(server, "set_web_entry", domain="Example.ORG", access_level="blocked")
    assert out["status"] == "preview"
    assert out["before"] == {"exists": False, "access_level": None}
    assert out["after"] == {"exists": True, "access_level": "blocked"}
    assert out["details"]["domain"] == "example.org" and out["details"]["new_entry"] is True
    assert "Ajouter example.org" in out["change"]
    assert portal.posts == [] and audit(log) == []


async def test_preview_warns_when_a_time_limit_would_be_replaced(settings):
    portal = FakePortal([{**DEFAULT_ITEM, "entry": "video.example", "kind": 8}])
    server, _ = setup(settings, portal)
    out = await call(server, "set_web_entry", domain="video.example", access_level="allowed")
    assert out["before"]["access_level"] == "time_limit"
    assert "limite de temps" in out["details"]["warnings"][0]
    assert portal.posts == []


# --- set_web_entry: create ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "level,kind,opt", [("allowed", 71, 0), ("allowed_plus", 7, 3), ("blocked", 5, 0)]
)
async def test_creating_an_entry_sends_the_web_client_shape(settings, level, kind, opt):
    portal = FakePortal()
    server, log = setup(settings, portal)
    out = await call(
        server, "set_web_entry", domain="new.example", access_level=level, confirm=True
    )
    [[item]] = portal.posts
    assert item["entry"] == "new.example" and item["kind"] == kind and item["optBonusType"] == opt
    assert item["description"] == "" and item["blockedTimesCB"] == "0" * 168
    assert item["isTimeLimitActive"] is False and item["isWeekdayLimitActive"] is False
    assert item["optBonusValue"] == "00:05|00:10"
    assert out["status"] == "applied" and out["pending_sync"] is False
    assert out["after"] == {"exists": True, "access_level": level}
    [row] = audit(log)
    assert row["tool"] == "set_web_entry"
    assert row["args"] == {"domain": "new.example", "access_level": level}


# --- set_web_entry: modify ----------------------------------------------------------------------


async def test_changing_an_existing_entry_keeps_every_other_field(settings):
    portal = FakePortal([DEFAULT_ITEM])
    server, _ = setup(settings, portal)
    out = await call(
        server, "set_web_entry", domain="antolin.de", access_level="blocked", confirm=True
    )
    [[sent]] = portal.posts
    assert sent["kind"] == 5 and sent["optBonusType"] == 0
    assert sent["id"] == 19 and sent["applicationID"] == 0  # identity fields are preserved
    assert sent["timeLimitMonth"] == "90:00"  # so are the stored limit values
    assert sent["installDate"] == "2026-11-28"
    assert out["before"]["access_level"] == "allowed" and out["after"]["access_level"] == "blocked"
    assert "Passer antolin.de" in out["change"]


async def test_lookup_is_case_insensitive_and_uses_the_stored_name(settings):
    portal = FakePortal([DEFAULT_ITEM])
    server, _ = setup(settings, portal)
    await call(
        server, "set_web_entry", domain="ANTOLIN.DE", access_level="allowed_plus", confirm=True
    )
    [[sent]] = portal.posts
    assert sent["entry"] == "antolin.de" and sent["kind"] == 7 and sent["optBonusType"] == 3
    assert len(portal.items) == 1  # no duplicate with another case


# --- set_web_entry: validation and failure ------------------------------------------------------


@pytest.mark.parametrize(
    "domain,level,match",
    [
        ("https://example.org", "blocked", "nom d'hôte"),
        ("example.org/path", "blocked", "nom d'hôte"),
        ("localhost", "blocked", "nom d'hôte"),
        ("example.org", "time_limit", "access_level"),
        ("example.org", "group", "access_level"),
        ("example.org", "", "access_level"),
    ],
)
async def test_invalid_input_is_rejected_before_any_call(settings, domain, level, match):
    portal = FakePortal()
    server, log = setup(settings, portal)
    with pytest.raises(Exception, match=match):
        await call(server, "set_web_entry", domain=domain, access_level=level, confirm=True)
    assert portal.calls == [] and portal.posts == [] and audit(log) == []


async def test_write_not_visible_is_pending_after_a_bounded_wait(settings):
    portal = FakePortal(apply_effect=False)
    server, log = setup(settings, portal)
    out = await call(
        server, "set_web_entry", domain="new.example", access_level="allowed", confirm=True
    )
    assert out["pending_sync"] is True and len(SLEPT) == 3 and len(portal.posts) == 1
    assert audit(log)[0]["pending_sync"] is True


# --- remove_web_entry ---------------------------------------------------------------------------


async def test_remove_preview_then_confirm(settings):
    portal = FakePortal([DEFAULT_ITEM])
    server, log = setup(settings, portal)
    prev = await call(server, "remove_web_entry", domain="antolin.de")
    assert prev["status"] == "preview" and "niveau actuel : autorisé" in prev["change"]
    assert prev["before"] == {"exists": True, "access_level": "allowed"}
    assert portal.deletes == [] and audit(log) == []
    out = await call(server, "remove_web_entry", domain="antolin.de", confirm=True)
    assert portal.deletes == [["antolin.de"]]
    assert out["status"] == "applied" and out["after"] == {"exists": False, "access_level": None}
    assert out["pending_sync"] is False and portal.items == {}
    assert audit(log)[0]["tool"] == "remove_web_entry"


async def test_remove_unknown_domain_fails_without_any_write(settings):
    portal = FakePortal([DEFAULT_ITEM])
    server, log = setup(settings, portal)
    with pytest.raises(Exception, match="n'est pas dans la liste web"):
        await call(server, "remove_web_entry", domain="other.example", confirm=True)
    assert portal.deletes == [] and audit(log) == []


async def test_remove_only_deletes_the_requested_entry(settings):
    other = {**DEFAULT_ITEM, "id": 20, "entry": "keep.example"}
    portal = FakePortal([DEFAULT_ITEM, other])
    server, _ = setup(settings, portal)
    await call(server, "remove_web_entry", domain="ANTOLIN.de", confirm=True)
    assert portal.deletes == [["antolin.de"]] and list(portal.items) == ["keep.example"]


async def test_remove_failure_is_audited(settings):
    portal = FakePortal([DEFAULT_ITEM], delete_error=RuntimeError("down"))
    server, log = setup(settings, portal)
    with pytest.raises(Exception, match="inattendue"):
        await call(server, "remove_web_entry", domain="antolin.de", confirm=True)
    assert audit(log)[0]["result"] == "error"


# --- real client: DELETE with a JSON body, POST with an array, no JSON reply required ----------


@respx.mock(assert_all_called=False)
async def test_client_sends_delete_with_a_json_body_and_accepts_any_reply(respx_mock, settings):
    respx_mock.post(f"{BASE_URL}login").respond(json={"sessionID": SESSION})
    respx_mock.get(f"{BASE_URL}login/mfa/status").respond(json={"enabled": False})
    delete = respx_mock.delete(f"{BASE_URL}weblist").respond(200, content=b"")
    post = respx_mock.post(f"{BASE_URL}weblist").respond(200, content=b"OK")
    client = PortalClient(settings)
    try:
        await client.delete("weblist", ["a.example", "b.example"], device_id="d", expect_json=False)
        await client.post("weblist", [{"entry": "a.example"}], device_id="d", expect_json=False)
    finally:
        await client.aclose()
    assert json.loads(delete.calls[0].request.content) == ["a.example", "b.example"]
    assert delete.calls[0].request.headers["X-pcId"] == "d"
    assert json.loads(post.calls[0].request.content) == [{"entry": "a.example"}]


@respx.mock(assert_all_called=False)
async def test_client_delete_is_not_retried_on_5xx_but_is_on_429(respx_mock, settings):
    from salfeld_mcp.errors import PortalUnavailableError

    respx_mock.post(f"{BASE_URL}login").respond(json={"sessionID": SESSION})
    respx_mock.get(f"{BASE_URL}login/mfa/status").respond(json={"enabled": False})
    route = respx_mock.delete(f"{BASE_URL}weblist")
    route.side_effect = [httpx.Response(429), httpx.Response(502)]
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    client = PortalClient(settings, sleep=sleep)
    try:
        with pytest.raises(PortalUnavailableError):
            await client.delete("weblist", ["a.example"], device_id="d")
    finally:
        await client.aclose()
    assert route.call_count == 2 and slept == [2.0]


async def test_web_allowed_plus_keeps_its_existing_option(settings):
    item = {**DEFAULT_ITEM, "entry": "learn.example", "kind": 7, "optBonusType": 2}
    portal = FakePortal([item])
    server, _ = setup(settings, portal)
    await call(
        server, "set_web_entry", domain="learn.example", access_level="allowed_plus", confirm=True
    )
    assert portal.posts[0][0]["optBonusType"] == 2
