from dataclasses import replace

import pytest

from ariston_mcp.client import AristonClient
from ariston_mcp.config import load_settings
from ariston_mcp.context import AppContext
from ariston_mcp.server import build_server

from .fakes import BASE_URL, GATEWAY, PASSWORD, USER, FakePortal


def make_settings(tmp_path, **extra):
    env = {
        "ARISTON_USER": USER,
        "ARISTON_PASSWORD": PASSWORD,
        "ARISTON_GATEWAY_ID": GATEWAY,
        "ARISTON_BASE_URL": BASE_URL,
        "ARISTON_AUDIT_LOG": str(tmp_path / "audit.jsonl"),
        "ARISTON_MIN_REQUEST_INTERVAL_MS": "0",
        **extra,
    }
    return load_settings(env, env_file=tmp_path / "none.env")


@pytest.fixture
def settings(tmp_path):
    return make_settings(tmp_path)


@pytest.fixture
def portal():
    return FakePortal()


class Sleeps(list):
    def __bool__(self) -> bool:  # an empty list is falsy: `sleep or asyncio.sleep` must keep it
        return True

    async def __call__(self, seconds: float) -> None:
        self.append(seconds)


@pytest.fixture
def sleeps():
    return Sleeps()


@pytest.fixture
def make_app(portal, sleeps):
    def make(settings, **overrides):
        s = replace(settings, **overrides)
        client = AristonClient(s, transport=portal.transport(), sleep=sleeps, pacing_sleep=sleeps)
        return AppContext.create(s, client=client, sleep=sleeps), s

    return make


@pytest.fixture
def app(settings, make_app):
    return make_app(settings)[0]


@pytest.fixture
def server(settings, app):
    return build_server(settings, app)
