"""Live tests talk to the REAL TP-Link cloud and plug.

- `tapo_live`        : read-only, needs TAPO_LIVE=1
- `tapo_live_write`  : writes and restores, also needs TAPO_LIVE_WRITE=1
"""

import json
import os

import pytest

from tapo_mcp.config import load_settings
from tapo_mcp.context import AppContext
from tapo_mcp.server import build_server

_GATES = (
    ("tapo_live", ("TAPO_LIVE",)),
    ("tapo_live_write", ("TAPO_LIVE", "TAPO_LIVE_WRITE")),
)


def pytest_collection_modifyitems(config, items):
    for item in items:
        for marker, variables in _GATES:
            if marker not in item.keywords:
                continue
            missing = [v for v in variables if os.environ.get(v) != "1"]
            if missing:
                item.add_marker(pytest.mark.skip(reason=f"set {', '.join(missing)}=1 to run"))


@pytest.fixture
async def app():
    context = AppContext.create(load_settings())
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
