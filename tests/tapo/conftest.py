from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from tapo_mcp.client import TapoClient
from tapo_mcp.config import load_settings
from tapo_mcp.context import AppContext
from tapo_mcp.server import build_server

from .fakes import ENTRY, PASSWORD, USER, FakeCloud

NOW = datetime(2026, 12, 9, 20, 0, 0, tzinfo=ZoneInfo("Europe/Paris"))


def make_settings(tmp_path, **extra):
    env = {
        "TAPO_USER": USER,
        "TAPO_PASSWORD": PASSWORD,
        "TAPO_BASE_URL": ENTRY,
        "TAPO_TIMEZONE": "Europe/Paris",
        "TAPO_AUDIT_LOG": str(tmp_path / "audit.jsonl"),
        "TAPO_MIN_REQUEST_INTERVAL_MS": "0",
        **extra,
    }
    return load_settings(env, env_file=tmp_path / "none.env")


class Sleeps(list):
    def __bool__(self) -> bool:  # an empty list is falsy: `sleep or asyncio.sleep` must keep it
        return True

    async def __call__(self, seconds: float) -> None:
        self.append(seconds)


@pytest.fixture
def settings(tmp_path):
    return make_settings(tmp_path)


@pytest.fixture
def cloud():
    return FakeCloud()


@pytest.fixture
def sleeps():
    return Sleeps()


@pytest.fixture
def make_app(cloud, sleeps):
    def make(settings, **overrides):
        s = replace(settings, **overrides)
        client = TapoClient(s, transport=cloud.transport(), sleep=sleeps, pacing_sleep=sleeps)
        return AppContext.create(s, client=client, now=lambda: NOW, sleep=sleeps), s

    return make


@pytest.fixture
def app(settings, make_app):
    return make_app(settings)[0]


@pytest.fixture
def server(settings, app):
    return build_server(settings, app)
