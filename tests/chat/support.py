"""Test support for mcp_chat: a demo MCP server over real HTTP and a scripted LLM."""

from __future__ import annotations

import asyncio
import json
import socket

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from strands.models import Model

TOKEN = "chat-test-token-0123456789"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def build_demo_server(calls: list[tuple]) -> MCPServer:
    """A tiny MCP server with one tool of each kind the approval policies care about."""
    server = MCPServer("demo")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    async def read_thing(name: str) -> str:
        """Read something."""
        calls.append(("read_thing", name))
        return f"value of {name}"

    @server.tool(annotations=ToolAnnotations(read_only_hint=False))
    async def write_thing(value: int, confirm: bool = False) -> str:
        """Write something; without confirm it only previews."""
        if not confirm:
            return f"preview: would set {value}"
        calls.append(("write_thing", value))
        return f"applied {value}"

    @server.tool(annotations=ToolAnnotations(read_only_hint=False))
    async def plain_write(x: int) -> str:
        """A write tool with no preview step."""
        calls.append(("plain_write", x))
        return f"done {x}"

    @server.tool()
    async def unannotated(x: int) -> str:
        """A tool that declares nothing about itself."""
        calls.append(("unannotated", x))
        return f"ok {x}"

    return server


def build_other_server(calls: list[tuple]) -> MCPServer:
    """A second demo server, with tool names that differ from the first one's."""
    server = MCPServer("other")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    async def read_other(name: str) -> str:
        """Read something on the other server."""
        calls.append(("read_other", name))
        return f"other value of {name}"

    @server.tool(annotations=ToolAnnotations(read_only_hint=False))
    async def write_other(value: int, confirm: bool = False) -> str:
        """Write on the other server; without confirm it only previews."""
        if not confirm:
            return f"other preview: would set {value}"
        calls.append(("write_other", value))
        return f"other applied {value}"

    return server


def build_overlap_server(calls: list[tuple]) -> MCPServer:
    """A server with one tool named like a tool of the demo server, and one tool of its own."""
    server = MCPServer("overlap")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    async def read_thing(name: str) -> str:
        """Same name as on the demo server."""
        calls.append(("read_thing", name))
        return f"overlap value of {name}"

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    async def read_extra(name: str) -> str:
        """A tool that only this server has."""
        calls.append(("read_extra", name))
        return f"extra value of {name}"

    return server


class BearerGate:
    """Minimal ASGI check used by the demo server (the package under test has none)."""

    def __init__(self, app, token: str) -> None:
        self.app, self.token = app, f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            if headers.get(b"authorization") != self.token:
                await send({"type": "http.response.start", "status": 401, "headers": []})
                await send({"type": "http.response.body", "body": b""})
                return
        await self.app(scope, receive, send)


class RunningDemo:
    """Serves the demo MCP server on a real socket for the duration of a test."""

    def __init__(self, token: str | None = None, build=build_demo_server) -> None:
        self.calls: list[tuple] = []
        app = build(self.calls).streamable_http_app(stateless_http=True)
        if token:
            app = BearerGate(app, token)
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}/mcp"
        config = uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="error")
        self.server = uvicorn.Server(config)

    async def __aenter__(self) -> RunningDemo:
        self.task = asyncio.create_task(self.server.serve())
        for _ in range(200):
            if self.server.started:
                return self
            await asyncio.sleep(0.05)
        raise RuntimeError("demo server did not start")

    async def __aexit__(self, *exc: object) -> None:
        self.server.should_exit = True
        await self.task


def say(text: str) -> tuple:
    return ("text", text)


def cut_off(text: str) -> tuple:
    """A reply the model had to stop because it reached its maximum length (max_tokens)."""
    return ("text", text, "max_tokens")


def call(tool_name: str, /, **arguments) -> tuple:
    return ("tool", tool_name, arguments)


class ScriptedModel(Model):
    """A fake LLM that plays a fixed script, one step per model call."""

    def __init__(self, script: list[tuple]) -> None:
        self.script = list(script)
        self.seen: list[dict] = []

    def update_config(self, **model_config) -> None:
        pass

    def get_config(self) -> dict:
        return {}

    async def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        raise NotImplementedError
        yield  # pragma: no cover

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.seen.append(
            {
                "system_prompt": system_prompt,
                "tools": sorted(t["name"] for t in (tool_specs or [])),
                "messages": len(messages),
            }
        )
        step = self.script.pop(0) if self.script else say("(fin du scénario)")
        yield {"messageStart": {"role": "assistant"}}
        if step[0] == "text":
            yield {"contentBlockStart": {"start": {}, "contentBlockIndex": 0}}
            yield {"contentBlockDelta": {"delta": {"text": step[1]}, "contentBlockIndex": 0}}
            yield {"contentBlockStop": {"contentBlockIndex": 0}}
            stop = step[2] if len(step) > 2 else "end_turn"
        else:
            _, name, arguments = step
            tool_id = f"call-{len(self.seen)}"
            yield {
                "contentBlockStart": {
                    "start": {"toolUse": {"toolUseId": tool_id, "name": name}},
                    "contentBlockIndex": 0,
                }
            }
            yield {
                "contentBlockDelta": {
                    "delta": {"toolUse": {"input": json.dumps(arguments)}},
                    "contentBlockIndex": 0,
                }
            }
            yield {"contentBlockStop": {"contentBlockIndex": 0}}
            stop = "tool_use"
        yield {"messageStop": {"stopReason": stop}}
        yield {
            "metadata": {
                "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
                "metrics": {"latencyMs": 1},
            }
        }
