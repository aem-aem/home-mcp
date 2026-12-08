"""Helpers shared by the tool definitions of every server."""

from __future__ import annotations

import functools
import logging
import time
from collections.abc import Awaitable, Callable
from typing import ParamSpec, TypeVar

from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import callcount
from .errors import ServerError

P = ParamSpec("P")
R = TypeVar("R")

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=True)


def write_annotations(*, idempotent: bool) -> ToolAnnotations:
    return ToolAnnotations(
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=idempotent,
        open_world_hint=True,
    )


def make_safe_tool(
    log: logging.Logger, trace_log: logging.Logger
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[R]]]:
    """Build the `safe_tool` decorator of a server.

    It converts our errors into clean tool errors, hides the details of unexpected ones, and logs
    the number of portal calls made by each tool call on `trace_log` (shown only with --trace).
    """

    def safe_tool(func: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        @functools.wraps(func)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            started = time.monotonic()
            with callcount.track() as calls:
                try:
                    return await func(*args, **kwargs)
                except ServerError as exc:
                    raise ToolError(str(exc)) from None
                except ToolError:
                    raise
                except Exception as exc:  # noqa: BLE001 - never leak internals or secrets
                    log.error("unexpected error in %s: %s", func.__name__, type(exc).__name__)
                    raise ToolError(f"Erreur interne inattendue ({type(exc).__name__})") from None
                finally:
                    trace_log.info(
                        "tool %s: %d portal call(s) in %d ms",
                        func.__name__,
                        calls[0],
                        (time.monotonic() - started) * 1000,
                    )

        return wrapper

    return safe_tool
