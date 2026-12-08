"""HTTP client for the Salfeld portal: session, retries, 401 handling, serialisation."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

import httpx

from .. import __version__
from ..config import Settings
from ..errors import (
    AuthError,
    MfaRequiredError,
    PortalUnavailableError,
    UnexpectedResponseError,
)
from ..logging_setup import register_secrets
from . import callcount, endpoints
from .pacing import Pacer
from .trace import ApiTrace

log = logging.getLogger("salfeld_mcp.portal")

USER_AGENT = f"salfeld-mcp/{__version__} (unofficial; personal use)"
RETRY_DELAYS = (0.5, 1.5)  # two retries on network errors and 5xx, GET only
# HTTP 429 means the portal did not take the request into account, so retrying is safe even
# for POST. Observed in live tests when ~10 calls are sent within a few seconds.
RATE_LIMIT_DELAYS = (2.0, 5.0, 10.0)
MAX_RETRY_AFTER = 30.0
_RETRY_STATUS = {500, 502, 503, 504}

Sleep = Callable[[float], Awaitable[None]]


class PortalClient:
    """Async client. One request at a time; lazy login; one re-login on 401."""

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
        self._trace = ApiTrace(settings.base_url, settings.trace_api, settings.trace_api_chars)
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
        self._session_id: str | None = None

    # --- public API ------------------------------------------------------------------------

    async def get(
        self,
        path: str,
        *,
        device_id: str | None = None,
        params: dict[str, Any] | None = None,
        expect_json: bool = True,
    ) -> Any:
        return await self._request(
            "GET", path, device_id=device_id, params=params, retry=True, expect_json=expect_json
        )

    async def post(
        self,
        path: str,
        body: dict[str, Any] | list[Any],
        *,
        device_id: str | None = None,
        expect_json: bool = True,
    ) -> Any:
        # POST is never retried on network/5xx errors: a write may have been applied.
        return await self._request(
            "POST", path, device_id=device_id, json=body, retry=False, expect_json=expect_json
        )

    async def delete(
        self,
        path: str,
        body: list[Any],
        *,
        device_id: str | None = None,
        expect_json: bool = True,
    ) -> Any:
        """DELETE with a JSON body (the portal API takes the names to delete in the body).

        Treated like POST: never retried on network or 5xx errors, retried on HTTP 429.
        """
        return await self._request(
            "DELETE", path, device_id=device_id, json=body, retry=False, expect_json=expect_json
        )

    async def aclose(self) -> None:
        """Best-effort logout, then close. Never raises."""
        try:
            async with self._lock:
                if self._session_id:
                    await self._http.post(
                        endpoints.LOGOUT,
                        json=endpoints.logout_body(self._session_id),
                        headers={"X-sessionId": self._session_id},
                    )
        except Exception as exc:  # noqa: BLE001 - shutdown must not fail
            log.debug("logout failed: %s", type(exc).__name__)
        finally:
            self._session_id = None
            with contextlib.suppress(Exception):
                await self._http.aclose()

    # --- internals -------------------------------------------------------------------------

    def _now(self) -> datetime:
        return datetime.now(self._settings.timezone)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        device_id: str | None,
        retry: bool,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | list[Any] | None = None,
        expect_json: bool = True,
    ) -> Any:
        async with self._lock:
            if self._session_id is None:
                await self._login()
            response = await self._send(method, path, device_id, retry, params, json)
            if response.status_code == 401:
                self._raise_if_mfa(response)
                log.info("session rejected, logging in again")
                self._session_id = None
                await self._login()
                response = await self._send(method, path, device_id, retry, params, json)
                if response.status_code == 401:
                    self._raise_if_mfa(response)
                    raise AuthError("Session refusée par le portail après reconnexion")
            return self._decode(path, response, expect_json)

    async def _send(
        self,
        method: str,
        path: str,
        device_id: str | None,
        retry: bool,
        params: dict[str, Any] | None,
        json: dict[str, Any] | list[Any] | None,
    ) -> httpx.Response:
        headers = {"X-sessionId": self._session_id or ""}
        if device_id:
            headers["X-pcId"] = device_id
        delays = RETRY_DELAYS if retry else ()
        attempt = 0  # network errors and 5xx (GET only)
        limited = 0  # HTTP 429 (GET and POST)
        while True:
            try:
                response = await self._http.request(
                    method, path, headers=headers, params=params, json=json
                )
            except httpx.TransportError as exc:
                self._trace.failed(method, path, device_id, exc)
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
        response = await self._http.post(
            endpoints.LOGIN, json=endpoints.login_body(s.email, s.password, self._now())
        )
        if response.status_code in (401, 403):
            raise AuthError("Connexion refusée par le portail (identifiants invalides ?)")
        if response.status_code >= 400:
            raise PortalUnavailableError(f"HTTP {response.status_code} à la connexion")
        data = self._decode(endpoints.LOGIN, response)
        session_id = data.get("sessionID") if isinstance(data, dict) else None
        if not isinstance(session_id, str) or not session_id:
            raise UnexpectedResponseError(endpoints.LOGIN, "sessionID")
        if data.get("isLocked"):
            raise AuthError("Compte verrouillé par le portail")
        register_secrets(session_id)

        # Same flow as the web client: after login, ask whether a second factor is pending.
        mfa = await self._http.get(endpoints.MFA_STATUS, headers={"X-sessionId": session_id})
        if mfa.status_code == 200:
            try:
                enabled = bool(mfa.json().get("enabled"))
            except (ValueError, AttributeError):
                enabled = False
            if enabled:
                raise MfaRequiredError()
        elif mfa.status_code == 401 and mfa.headers.get("X-Mfa-Required") == "1":
            raise MfaRequiredError()
        self._session_id = session_id
        log.info("logged in")

    @staticmethod
    def _raise_if_mfa(response: httpx.Response) -> None:
        if response.headers.get("X-Mfa-Required") == "1":
            raise MfaRequiredError()

    @staticmethod
    def _decode(path: str, response: httpx.Response, expect_json: bool = True) -> Any:
        if response.status_code >= 500 or response.status_code == 429:
            raise PortalUnavailableError(f"HTTP {response.status_code}")
        if response.status_code >= 400:
            raise PortalUnavailableError(f"HTTP {response.status_code} sur {path.split('?')[0]}")
        if not response.content:
            return None
        if not expect_json:
            return response.text
        try:
            return response.json()
        except ValueError as exc:
            raise UnexpectedResponseError(path.split("?")[0], "corps JSON") from exc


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
