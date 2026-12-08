"""One log line per call made to a portal.

Every HTTP request goes through httpx event hooks, so nothing is missed: normal calls, login,
logout and every retry. Lines go to the logger given by the server (stderr, never stdout, which
carries the MCP protocol).

What is never written, in any mode: the body of any call whose path starts with one of
`secret_path_prefixes` (a login: its request holds the credentials, its response the session),
and every secret registered with `register_secrets` (masked by the log filter).
Bodies (mode `bodies`) can hold personal data: use that mode on purpose.
"""

from __future__ import annotations

import logging
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

MODES = ("off", "calls", "bodies")
DEFAULT_MODE = "calls"
DEFAULT_CHARS = 500
_T0 = "mcp_kit_trace_t0"


def _size(num_bytes: int) -> str:
    return f"{num_bytes} B" if num_bytes < 1024 else f"{num_bytes / 1024:.1f} kB"


def _short(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    if limit <= 0 or len(flat) <= limit:
        return flat
    return f"{flat[:limit]}… (+{len(flat) - limit} chars)"


class ApiTrace:
    def __init__(
        self,
        base_url: str,
        mode: str = DEFAULT_MODE,
        chars: int = DEFAULT_CHARS,
        *,
        logger_name: str,
        device_header: str | None = None,
        secret_path_prefixes: tuple[str, ...] = ("login",),
    ) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown trace mode: {mode}")
        self.mode = mode
        self.chars = chars
        self._log = logging.getLogger(logger_name)
        self._device_header = device_header
        self._secret_prefixes = secret_path_prefixes
        self._prefix = urlsplit(base_url).path.rstrip("/") + "/"

    @property
    def enabled(self) -> bool:
        return self.mode != "off"

    def hooks(self) -> dict[str, list[Any]]:
        """Event hooks to give to httpx.AsyncClient(event_hooks=...)."""
        if not self.enabled:
            return {}
        return {"request": [self._on_request], "response": [self._on_response]}

    # --- helpers -------------------------------------------------------------------------------

    def path_of(self, request: httpx.Request) -> str:
        """Path relative to the API base, with the query string (setting names, no secrets)."""
        raw = request.url.raw_path.decode("ascii", "replace")
        return raw.removeprefix(self._prefix.rstrip("/")).lstrip("/")

    def _device(self, request: httpx.Request) -> str:
        device = request.headers.get(self._device_header) if self._device_header else None
        return f" [dev {device[:6]}…]" if device else ""

    def _is_login(self, path: str) -> bool:
        return path.split("?", 1)[0].startswith(self._secret_prefixes)

    # --- hooks -----------------------------------------------------------------------------------

    async def _on_request(self, request: httpx.Request) -> None:
        request.extensions[_T0] = time.monotonic()

    async def _on_response(self, response: httpx.Response) -> None:
        request = response.request
        path = self.path_of(request)
        elapsed_ms = round(
            (time.monotonic() - request.extensions.get(_T0, time.monotonic())) * 1000
        )
        line = f"api {request.method} {path}{self._device(request)} -> {response.status_code}"
        if self.mode == "bodies" and not self._is_login(path):
            await response.aread()
            line += f" in {elapsed_ms} ms ({_size(len(response.content))})"
            line += self._bodies(request, response)
        else:
            size = response.headers.get("content-length")
            line += f" in {elapsed_ms} ms" + (
                f" ({_size(int(size))})" if size and size.isdigit() else ""
            )
        self._log.info("%s", line)

    def _bodies(self, request: httpx.Request, response: httpx.Response) -> str:
        parts = []
        try:
            sent = request.content
        except httpx.RequestNotRead:
            sent = b""
        if sent:
            parts.append(f"req={_short(sent.decode('utf-8', 'replace'), self.chars)}")
        if response.content:
            parts.append(f"resp={_short(response.text, self.chars)}")
        return (" | " + " | ".join(parts)) if parts else ""

    # --- called by the client when no response came back ------------------------------------

    def failed(self, method: str, path: str, device_id: str | None, exc: BaseException) -> None:
        if not self.enabled:
            return
        device = f" [dev {device_id[:6]}…]" if device_id else ""
        self._log.info("api %s %s%s -> ERROR %s", method, path, device, type(exc).__name__)
