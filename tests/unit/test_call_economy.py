"""The number of calls made to the portal: counting, pacing, and the device-list cache."""

import asyncio
import json
import logging
from dataclasses import replace

import pytest

from salfeld_mcp.context import AppContext
from salfeld_mcp.errors import AmbiguousDeviceError, DeviceNotFoundError
from salfeld_mcp.portal import callcount
from salfeld_mcp.portal.pacing import Pacer
from salfeld_mcp.server import build_server
from salfeld_mcp.services.devices import DeviceService

from .fakes import STATUS, FakeClient, device
from .test_web_entries import DEFAULT_ITEM
from .test_web_entries import FakePortal as WebPortal

PARIS = "Europe/Paris"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def devices_client(*names):
    return FakeClient({("GET", "service/devices"): [device(f"id-{n}", n) for n in names]})


def device_reads(client):
    return [c for c in client.calls if c[1] == "service/devices"]


# --- the call counter -----------------------------------------------------------------------------


def test_the_counter_counts_inside_the_block_and_ignores_the_rest():
    callcount.record()  # outside any tool call: a no-op, never an error
    with callcount.track() as n:
        callcount.record()
        callcount.record()
    callcount.record()
    assert n[0] == 2


async def test_concurrent_tool_calls_never_mix_their_counters():
    async def work(times):
        with callcount.track() as n:
            for _ in range(times):
                callcount.record()
                await asyncio.sleep(0)
            return n[0]

    assert await asyncio.gather(work(3), work(5), work(1)) == [3, 5, 1]


async def test_every_tool_call_logs_how_many_portal_calls_it_made(settings, caplog):
    client = FakeClient(
        {("GET", "service/devices"): [device()], ("POST", "cbsync/v2/statusinfo"): STATUS}
    )
    server = build_server(settings, AppContext.create(settings, client=client))
    with caplog.at_level(logging.INFO, logger="salfeld_mcp.portal.api"):
        await server.call_tool("get_device_status", {})
    [line] = [r.getMessage() for r in caplog.records if r.name == "salfeld_mcp.portal.api"]
    assert line.startswith("tool get_device_status: ") and "portal call(s) in" in line


async def test_the_count_is_logged_even_when_the_tool_fails(settings, caplog):
    server = build_server(settings, AppContext.create(settings, client=devices_client("A", "B")))
    with (
        caplog.at_level(logging.INFO, logger="salfeld_mcp.portal.api"),
        pytest.raises(Exception, match="device"),
    ):
        await server.call_tool("get_device_status", {})
    assert any(r.getMessage().startswith("tool get_device_status:") for r in caplog.records)


# --- pacing ---------------------------------------------------------------------------------------


async def test_requests_closer_than_the_minimum_interval_are_delayed():
    clock, slept = Clock(), []

    async def sleep(seconds):
        slept.append(round(seconds, 3))
        clock.now += seconds

    pacer = Pacer(0.25, sleep=sleep, clock=clock)
    await pacer.on_request(None)  # first request: never waits
    clock.now += 0.05
    await pacer.on_request(None)  # 50 ms after the previous one: waits the remaining 200 ms
    clock.now += 1.0
    await pacer.on_request(None)  # long after: no wait
    assert slept == [0.2]


async def test_an_interval_of_zero_never_waits():
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    pacer = Pacer(0, sleep=sleep, clock=Clock())
    for _ in range(5):
        await pacer.on_request(None)
    assert slept == []


async def test_the_client_paces_every_request_including_login(settings):
    import httpx
    import respx

    from salfeld_mcp.portal.client import PortalClient

    waits = []

    async def pacing_sleep(seconds):
        waits.append(seconds)

    s = replace(settings, min_request_interval_ms=250)
    base = s.base_url
    with respx.mock(assert_all_called=False) as router:
        router.post(base + "login").mock(
            return_value=httpx.Response(200, json={"sessionID": "s" * 20})
        )
        router.get(base + "login/mfa/status").mock(
            return_value=httpx.Response(200, json={"enabled": False})
        )
        router.get(base + "service/devices").mock(return_value=httpx.Response(200, json=[]))
        router.post(base + "login/logout").mock(return_value=httpx.Response(200))
        client = PortalClient(s, pacing_sleep=pacing_sleep)
        await client.get("service/devices")
        await client.aclose()
    # login, mfa, devices, logout: four requests, so the three after the first were spaced
    assert len(waits) == 3 and all(0 < w <= 0.25 for w in waits)


# --- the device-list cache ------------------------------------------------------------------------


async def test_reads_reuse_the_device_list_within_the_ttl():
    clock, client = Clock(), devices_client("Test")
    svc = DeviceService(
        client, __import__("zoneinfo").ZoneInfo(PARIS), cache_seconds=60, clock=clock
    )
    await svc.resolve(None)
    clock.now += 30
    await svc.resolve(None)
    assert len(device_reads(client)) == 1


async def test_the_list_is_read_again_after_the_ttl():
    clock, client = Clock(), devices_client("Test")
    svc = DeviceService(
        client, __import__("zoneinfo").ZoneInfo(PARIS), cache_seconds=60, clock=clock
    )
    await svc.resolve(None)
    clock.now += 61
    await svc.resolve(None)
    assert len(device_reads(client)) == 2


async def test_a_write_always_reads_a_fresh_list():
    clock, client = Clock(), devices_client("Test")
    svc = DeviceService(
        client, __import__("zoneinfo").ZoneInfo(PARIS), cache_seconds=60, clock=clock
    )
    await svc.resolve(None)
    await svc.resolve(None, fresh=True)
    await svc.resolve(None, fresh=True)
    assert len(device_reads(client)) == 3


async def test_a_ttl_of_zero_means_no_cache_at_all():
    client = devices_client("Test")
    svc = DeviceService(client, __import__("zoneinfo").ZoneInfo(PARIS), cache_seconds=0)
    await svc.resolve(None)
    await svc.resolve(None)
    assert len(device_reads(client)) == 2


async def test_a_stale_cache_never_hides_a_device_that_was_just_added():
    clock = Clock()
    client = devices_client("Old")
    svc = DeviceService(
        client, __import__("zoneinfo").ZoneInfo(PARIS), cache_seconds=60, clock=clock
    )
    await svc.resolve(None)  # cached: one device
    client.routes[("GET", "service/devices")] = [device("id-Old", "Old"), device("id-New", "New")]
    assert (await svc.resolve("New")).device_id == "id-New"  # miss -> one fresh read -> found
    assert len(device_reads(client)) == 2


async def test_a_miss_is_confirmed_on_a_fresh_list_before_failing():
    clock, client = Clock(), devices_client("Test")
    svc = DeviceService(
        client, __import__("zoneinfo").ZoneInfo(PARIS), cache_seconds=60, clock=clock
    )
    await svc.resolve(None)
    with pytest.raises(DeviceNotFoundError):
        await svc.resolve("Nobody")
    assert len(device_reads(client)) == 2  # the failure was double-checked, not trusted


async def test_ambiguity_is_also_rechecked_once():
    client = devices_client("A", "B")
    svc = DeviceService(
        client, __import__("zoneinfo").ZoneInfo(PARIS), cache_seconds=60, clock=Clock()
    )
    await svc.resolve("A")
    with pytest.raises(AmbiguousDeviceError):
        await svc.resolve(None)


async def test_a_changed_device_id_is_picked_up_by_writes_even_with_a_warm_cache():
    """The cache must never make a write target a device id that has changed."""
    clock, client = Clock(), devices_client("Test")
    svc = DeviceService(
        client, __import__("zoneinfo").ZoneInfo(PARIS), cache_seconds=60, clock=clock
    )
    assert (await svc.resolve("Test")).device_id == "id-Test"
    client.routes[("GET", "service/devices")] = [device("id-NEW-HARDWARE", "Test")]
    assert (await svc.resolve("Test")).device_id == "id-Test"  # a read may use the old id...
    assert (
        await svc.resolve("Test", fresh=True)
    ).device_id == "id-NEW-HARDWARE"  # ...a write never


async def test_every_write_tool_asks_for_a_fresh_list(settings, monkeypatch):
    seen = []
    original = DeviceService.resolve

    async def spy(self, query, *, android_only=True, fresh=False):
        seen.append(fresh)
        return await original(self, query, android_only=android_only, fresh=fresh)

    monkeypatch.setattr(DeviceService, "resolve", spy)
    portal = WebPortal([DEFAULT_ITEM])
    app = AppContext.create(replace(settings, device_cache_seconds=60), client=portal)
    server = build_server(app.settings, app)
    await server.call_tool("list_devices", {})
    await server.call_tool("set_web_entry", {"domain": "x.example", "access_level": "blocked"})
    await server.call_tool("remove_web_entry", {"domain": "antolin.de"})
    assert seen == [True, True]  # both writes asked for a fresh list; list_devices is a read


# --- one read less per confirmed web write --------------------------------------------------------


async def test_a_confirmed_web_write_does_not_re_read_the_list_it_just_read(settings):
    portal = WebPortal([])
    app = AppContext.create(replace(settings, device_cache_seconds=0), client=portal)
    server = build_server(app.settings, app)
    await server.call_tool(
        "set_web_entry", {"domain": "x.example", "access_level": "blocked", "confirm": True}
    )
    lists = [c for c in portal.calls if c == ("GET", "weblist")]
    # a confirmed call used to read the list 3 times (plan, apply, read-back); the entry read for
    # the plan is now reused by the write, leaving the plan and the read-back
    assert len(lists) == 2
    assert json.loads(json.dumps(portal.posts)) and portal.posts[0][0]["entry"] == "x.example"
