"""Live tests talk to the real portal.

- `live`        : read-only, needs SALFELD_LIVE=1
- `live_write`  : writes and restores, also needs SALFELD_LIVE_WRITE=1
- `live_block`  : briefly blocks the phone, also needs SALFELD_LIVE_BLOCK=1
"""

import json
import os
from dataclasses import replace
from zoneinfo import ZoneInfo

import pytest

from salfeld_mcp.config import load_settings
from salfeld_mcp.context import AppContext
from salfeld_mcp.server import build_server

_GATES = (
    ("live", ("SALFELD_LIVE",)),
    ("live_write", ("SALFELD_LIVE", "SALFELD_LIVE_WRITE")),
    ("live_block", ("SALFELD_LIVE", "SALFELD_LIVE_WRITE", "SALFELD_LIVE_BLOCK")),
)


def pytest_collection_modifyitems(config, items):
    for item in items:
        for marker, variables in _GATES:
            if marker not in item.keywords:
                continue
            missing = [v for v in variables if os.environ.get(v) != "1"]
            if missing:
                item.add_marker(pytest.mark.skip(reason=f"set {', '.join(missing)}=1 to run"))


def _settings():
    s = load_settings()
    tz = os.environ.get("SALFELD_TIMEZONE")
    return replace(s, timezone=ZoneInfo(tz)) if tz else s


@pytest.fixture
async def app():
    context = AppContext.create(_settings())
    yield context
    await context.client.aclose()


@pytest.fixture
async def server(app):
    return build_server(app.settings, app)


@pytest.fixture
def call(server):
    """call("tool_name", arg=...) -> parsed JSON result of an MCP tool call."""

    async def _call(name, **args):
        result = await server.call_tool(name, args)
        return json.loads(result.content[0].text)

    return _call
