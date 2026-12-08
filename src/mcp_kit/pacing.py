"""Space out the requests sent to a portal.

Portals answer HTTP 429 when calls come in bursts. A short minimum delay between two requests
keeps every flow under that, so no retry (which would be one more call) is needed. Implemented
as an httpx request hook, so it covers every request: login, logout and retries included.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any


class Pacer:
    def __init__(
        self,
        min_interval: float,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.min_interval = max(0.0, min_interval)
        self._sleep = sleep
        self._clock = clock
        self._last: float | None = None

    async def on_request(self, request: Any) -> None:
        if self.min_interval > 0 and self._last is not None:
            wait = self._last + self.min_interval - self._clock()
            if wait > 0:
                await self._sleep(wait)
        self._last = self._clock()
