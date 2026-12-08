"""HTTP client for the Ariston NET portal: session, retries, session refusal, serialisation."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from mcp_kit import callcount
from mcp_kit.logging_setup import redact, register_secrets
from mcp_kit.pacing import Pacer
from mcp_kit.trace import ApiTrace

from . import __version__, endpoints
from .config import Settings
from .errors import AuthError, PortalUnavailableError, UnexpectedResponseError

log = logging.getLogger("ariston_mcp.portal")
API_LOGGER = "ariston_mcp.portal.api"

USER_AGENT = f"ariston-mcp/{__version__} (unofficial; personal use)"
AUTH_HEADER = "ar.authToken"
RETRY_DELAYS = (0.5, 1.5)  # two retries on network errors and 5xx, GET only
# HTTP 429 means the portal did not take the request into account, so retrying is safe even
# for POST.
RATE_LIMIT_DELAYS = (2.0, 5.0, 10.0)
MAX_RETRY_AFTER = 30.0
_RETRY_STATUS = {500, 502, 503, 504}
# The portal answers 405 (not 401) to a GET made with an invalid token: seen in the live check.
_SESSION_REFUSED = {401, 403, 405}

Sleep = Callable[[float], Awaitable[None]]


class AristonClient:
    """Async client. One request at a time; lazy login; one re-login when the session is refused."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
        pacing_sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._settings = settings
        self._sleep = sleep
        self._trace = ApiTrace(
            settings.base_url,
            settings.trace_api,
            settings.trace_api_chars,
            logger_name=API_LOGGER,
            secret_path_prefixes=(endpoints.LOGIN,),
        )
        self._pacer = Pacer(settings.min_request_interval_ms / 1000, sleep=pacing_sleep)
        trace_hooks = self._trace.hooks()
        # Order matters: wait first, count, and only then start the trace timer.
        hooks = {
            "request": [self._pacer.on_request, _count_request, *trace_hooks.get("request", [])],
            "response": trace_hooks.get("response", []),
        }
        self._http = httpx.AsyncClient(
            event_hooks=hooks,
            base_url=settings.base_url,
            timeout=httpx.Timeout(30.0, connect=10.0),
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            transport=transport,
        )
        self._lock = asyncio.Lock()
        self._token: str | None = None

    # --- public API ------------------------------------------------------------------------

    async def get(self, path: str) -> Any:
        return await self._request("GET", path, retry=True)

    async def post(self, path: str, body: dict[str, Any]) -> Any:
        # POST is never retried on network/5xx errors: a write may have been applied.
        return await self._request("POST", path, retry=False, json=body)

    async def aclose(self) -> None:
        self._token = None
        with contextlib.suppress(Exception):
            await self._http.aclose()

    # --- internals -------------------------------------------------------------------------

    async def _request(
        self, method: str, path: str, *, retry: bool, json: dict[str, Any] | None = None
    ) -> Any:
        async with self._lock:
            if self._token is None:
                await self._login()
            response = await self._send(method, path, retry, json)
            if response.status_code in _SESSION_REFUSED:
                log.info("session rejected, logging in again")
                self._token = None
                await self._login()
                response = await self._send(method, path, retry, json)
                if response.status_code in (401, 403):
                    raise AuthError("Session refusée par le portail après reconnexion")
            return self._decode(path, response)

    async def _send(
        self, method: str, path: str, retry: bool, json: dict[str, Any] | None
    ) -> httpx.Response:
        headers = {AUTH_HEADER: self._token or ""}
        delays = RETRY_DELAYS if retry else ()
        attempt = 0  # network errors and 5xx (GET only)
        limited = 0  # HTTP 429 (GET and POST)
        while True:
            try:
                response = await self._http.request(method, path, headers=headers, json=json)
            except httpx.TransportError as exc:
                self._trace.failed(method, path, None, exc)
                if attempt < len(delays):
                    await self._sleep(delays[attempt])
                    attempt += 1
                    continue
                raise PortalUnavailableError(type(exc).__name__) from exc
            if response.status_code == 429 and limited < len(RATE_LIMIT_DELAYS):
                delay = _retry_after(response) or RATE_LIMIT_DELAYS[limited]
                log.info("rate limited by the portal, waiting %.0f s", delay)
                await self._sleep(delay)
                limited += 1
                continue
            if response.status_code in _RETRY_STATUS and attempt < len(delays):
                await self._sleep(delays[attempt])
                attempt += 1
                continue
            return response

    async def _login(self) -> None:
        s = self._settings
        try:
            response = await self._http.post(
                endpoints.LOGIN, json=endpoints.login_body(s.user, s.password)
            )
        except httpx.TransportError as exc:
            self._trace.failed("POST", endpoints.LOGIN, None, exc)
            raise PortalUnavailableError(type(exc).__name__) from exc
        if response.status_code in (401, 403):
            raise AuthError("Connexion refusée par le portail Ariston (identifiants invalides ?)")
        if response.status_code >= 400:
            raise PortalUnavailableError(f"HTTP {response.status_code} à la connexion")
        data = self._decode(endpoints.LOGIN, response)
        token = data.get("token") if isinstance(data, dict) else None
        if not isinstance(token, str) or not token:
            raise UnexpectedResponseError(endpoints.LOGIN, "token")
        register_secrets(token)
        self._token = token
        log.info("logged in")

    @staticmethod
    def _decode(path: str, response: httpx.Response) -> Any:
        # The path can hold the gateway id: mask it (registered secret) in every message.
        shown = redact(path.split("?")[0])
        if response.status_code >= 500 or response.status_code == 429:
            raise PortalUnavailableError(f"HTTP {response.status_code}")
        if response.status_code >= 400:
            raise PortalUnavailableError(f"HTTP {response.status_code} sur {shown}")
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError:
            # A write may answer with a plain text body: not an error, the caller ignores it.
            return None


def _retry_after(response: httpx.Response) -> float | None:
    """Seconds from a numeric Retry-After header, capped; None when absent or not a number."""
    raw = response.headers.get("Retry-After")
    try:
        value = float(raw) if raw is not None else None
    except ValueError:
        return None
    if value is None or value <= 0:
        return None
    return min(value, MAX_RETRY_AFTER)


async def _count_request(request: httpx.Request) -> None:
    callcount.record()
