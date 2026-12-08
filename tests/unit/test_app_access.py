import json

import pytest

from salfeld_mcp.context import AppContext
from salfeld_mcp.server import build_server

from .fakes import device

CHROME = {
    "id": 0,
    "entry": "Chrome",
    "kind": 0,
    "description": "com.android.chrome",
    "applicationID": 2,
    "isTimeLimitActive": False,
    "timeLimitDay": "02:30",
    "timeLimitMonth": "90:00",
    "blockedTimesCB": "0" * 168,
    "InstallDate": "2018-06-07",
    "isDeleted": False,
    "optBonusType": 0,
    "optBonusValue": "00:05|00:10",
    "optBlocktimes": False,
}


def app_item(name, package, kind=0, option=0, app_id=10):
    return {
        **CHROME,
        "entry": name,
        "description": package,
        "kind": kind,
        "optBonusType": option,
        "applicationID": app_id,
    }


class FakePortal:
    """App list + item read + array POST, like the real portal (apps are keyed by name)."""

    def __init__(self, items, apply_effect=True, item_overrides=None):
        self.items = [dict(i) for i in items]  # a list: two apps may share a displayed name
        self.apply_effect = apply_effect
        self.item_overrides = item_overrides or {}
        self.posts: list[list[dict]] = []

    async def get(self, path, *, device_id=None, params=None, expect_json=True):
        if path == "service/devices":
            return [device()]
        if path == "applist/cb":
            return [
                {
                    "entry": i["entry"],
                    "details": i["description"],
                    "installDate": i["InstallDate"],
                    "kind": i["kind"],
                    "optType": i["optBonusType"],
                }
                for i in self.items
            ]
        if path.startswith("applist/cbitem/"):
            name = path.removeprefix("applist/cbitem/").replace("%20", " ")
            # keyed by displayed name only, like the real endpoint: the first match answers
            first = next(i for i in self.items if i["entry"] == name)
            return self.item_overrides.get(name) or dict(first)
        raise AssertionError(f"unexpected GET {path}")

    async def post(self, path, body, *, device_id=None, expect_json=True):
        assert path == "applist/cb" and device_id == "dev-1" and isinstance(body, list)
        assert expect_json is False
        self.posts.append(body)
        if self.apply_effect:
            for item in body:
                for i, existing in enumerate(self.items):
                    if (existing["entry"], existing["description"]) == (
                        item["entry"],
                        item["description"],
                    ):
                        self.items[i] = {**existing, **item}

    async def aclose(self):
        pass


SLEPT: list[float] = []


async def fake_sleep(seconds):
    SLEPT.append(seconds)


def setup(settings, portal):
    SLEPT.clear()
    app = AppContext.create(settings, client=portal, sleep=fake_sleep)
    return build_server(settings, app), settings.audit_log


async def call(server, **args):
    r = await server.call_tool("set_app_access_level", args)
    return json.loads(r.content[0].text)


def audit(path):
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def standard():
    return FakePortal(
        [
            CHROME,
            app_item("Contacts", "com.android.contacts", kind=1, option=3, app_id=3),
            app_item("Games", "com.games.one", kind=2, app_id=4),
            app_item("Child Control", "com.salfeld.cb3", app_id=5),
            app_item("Notes", "com.notes.a", app_id=6),
            app_item("Notes", "com.notes.b", app_id=7),
        ]
    )


async def test_preview_resolves_by_name_or_package_and_writes_nothing(settings):
    portal = standard()
    server, log = setup(settings, portal)
    by_name = await call(server, app_name="chrome", access_level="blocked")
    by_pkg = await call(server, app_name="COM.ANDROID.CHROME", access_level="blocked")
    assert by_name["status"] == by_pkg["status"] == "preview"
    assert by_name["before"] == {"access_level": "allowed"}
    assert by_name["after"] == {"access_level": "blocked"}
    assert by_name["details"]["package"] == "com.android.chrome"
    assert "ne pourra plus lancer" in by_name["details"]["warnings"][0]
    assert "Passer Chrome de « autorisé » à « bloqué »" in by_name["change"]
    assert portal.posts == [] and audit(log) == []


async def test_blocking_sends_the_item_with_kind_changed_and_everything_else_kept(settings):
    portal = standard()
    server, log = setup(settings, portal)
    out = await call(server, app_name="Chrome", access_level="blocked", confirm=True)
    [[sent]] = portal.posts
    assert sent["kind"] == 3 and sent["optBonusType"] == 0
    assert sent["entry"] == "Chrome" and sent["description"] == "com.android.chrome"
    assert sent["applicationID"] == 2 and sent["timeLimitMonth"] == "90:00"
    assert sent["installDate"] == "2018-06-07" and "InstallDate" not in sent
    assert out["status"] == "applied" and out["pending_sync"] is False
    assert out["after"] == {"access_level": "blocked"}
    [row] = audit(log)
    assert row["tool"] == "set_app_access_level"
    assert row["args"] == {"app": "com.android.chrome", "access_level": "blocked"}


@pytest.mark.parametrize(
    "level,kind,option", [("allowed", 0, 0), ("allowed_plus", 1, 3), ("blocked", 3, 0)]
)
async def test_each_writable_level_maps_to_the_right_codes(settings, level, kind, option):
    portal = standard()
    server, _ = setup(settings, portal)
    await call(server, app_name="Games", access_level=level, confirm=True)
    [[sent]] = portal.posts
    assert (sent["kind"], sent["optBonusType"]) == (kind, option)


async def test_replacing_a_time_limit_warns_in_the_preview(settings):
    server, _ = setup(settings, standard())
    out = await call(server, app_name="Games", access_level="allowed")
    assert "limite de temps" in out["details"]["warnings"][0]


async def test_allowed_plus_keeps_its_existing_option(settings):
    portal = FakePortal([app_item("Learn", "com.learn", kind=1, option=2, app_id=9)])
    server, _ = setup(settings, portal)
    await call(server, app_name="Learn", access_level="allowed_plus", confirm=True)
    assert portal.posts[0][0]["optBonusType"] == 2  # stop-timer option is not reset to 3


async def test_child_control_itself_is_protected(settings):
    portal = standard()
    server, log = setup(settings, portal)
    for query in ("Child Control", "com.salfeld.cb3"):
        with pytest.raises(Exception, match="protégé"):
            await call(server, app_name=query, access_level="blocked", confirm=True)
    assert portal.posts == [] and audit(log) == []


async def test_ambiguous_name_never_guesses(settings):
    portal = standard()
    server, _ = setup(settings, portal)
    with pytest.raises(Exception, match="Plusieurs applications"):
        await call(server, app_name="Notes", access_level="blocked", confirm=True)
    assert portal.posts == []


async def test_duplicate_names_the_portal_cannot_tell_apart_are_never_written_blindly(settings):
    """The item endpoint is keyed by name: asking for the 2nd "Notes" returns the 1st one."""
    portal = standard()
    server, log = setup(settings, portal)
    # the first of the two apps can be addressed by its package
    out = await call(server, app_name="com.notes.a", access_level="blocked", confirm=True)
    assert out["status"] == "applied"
    assert portal.items[4]["kind"] == 3 and portal.items[5]["kind"] == 0
    # the second one would be read back as the first: the write must be refused
    with pytest.raises(Exception, match="écriture annulée"):
        await call(server, app_name="com.notes.b", access_level="blocked", confirm=True)
    assert len(portal.posts) == 1
    assert portal.items[5]["kind"] == 0  # untouched


async def test_unknown_app_suggests_close_names(settings):
    server, _ = setup(settings, standard())
    with pytest.raises(Exception, match="Noms proches : Chrome"):
        await call(server, app_name="chro", access_level="blocked", confirm=True)


@pytest.mark.parametrize("bad", ["time_limit", "group", "bonus", "", "forbidden"])
async def test_non_writable_levels_are_rejected_before_any_call(settings, bad):
    portal = standard()
    server, log = setup(settings, portal)
    with pytest.raises(Exception, match="access_level"):
        await call(server, app_name="Chrome", access_level=bad, confirm=True)
    assert portal.posts == [] and audit(log) == []


async def test_a_mismatching_item_aborts_the_write(settings):
    wrong = app_item("Chrome", "com.other.chrome")
    portal = FakePortal([CHROME], item_overrides={"Chrome": wrong})
    server, log = setup(settings, portal)
    with pytest.raises(Exception, match="écriture annulée"):
        await call(server, app_name="Chrome", access_level="blocked", confirm=True)
    assert portal.posts == []
    assert audit(log)[0]["result"] == "error"


async def test_late_visibility_is_waited_for_then_reported_as_pending(settings):
    portal = FakePortal([CHROME], apply_effect=False)
    server, log = setup(settings, portal)
    out = await call(server, app_name="Chrome", access_level="blocked", confirm=True)
    assert out["pending_sync"] is True and out["after"] == {"access_level": "allowed"}
    assert len(SLEPT) == 3 and len(portal.posts) == 1
    assert audit(log)[0]["pending_sync"] is True
