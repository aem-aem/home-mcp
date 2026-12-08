"""Live tests talk to the REAL Ariston portal and heater.

- `ariston_live`        : read-only, needs ARISTON_LIVE=1
- `ariston_live_write`  : writes and restores, also needs ARISTON_LIVE_WRITE=1
"""

import json
import os

import pytest

from ariston_mcp.config import load_settings
from ariston_mcp.context import AppContext
from ariston_mcp.server import build_server

_GATES = (
    ("ariston_live", ("ARISTON_LIVE",)),
    ("ariston_live_write", ("ARISTON_LIVE", "ARISTON_LIVE_WRITE")),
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
