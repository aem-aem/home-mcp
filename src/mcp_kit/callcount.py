"""Count the portal calls made while one MCP tool call runs.

A ContextVar follows the asyncio task, so each tool call gets its own counter and concurrent tool
calls never mix their numbers. Light module: no httpx, no MCP.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_current: ContextVar[list[int] | None] = ContextVar("portal_calls", default=None)


def record() -> None:
    """Called for every request the client sends. A no-op outside a tracked tool call."""
    counter = _current.get()
    if counter is not None:
        counter[0] += 1


@contextmanager
def track() -> Iterator[list[int]]:
    """`with track() as n:` ... then `n[0]` is the number of requests sent inside the block."""
    counter = [0]
    token = _current.set(counter)
    try:
        yield counter
    finally:
        _current.reset(token)
