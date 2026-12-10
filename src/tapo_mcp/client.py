"""Client for the TP-Link cloud (Tapo side): signed requests, session in memory, two error levels.

What is sent and where is in `endpoints.py`. The session (token, refresh token, regional server) is
kept in memory only: nothing is written to disk. At most one login per process, one renewal on an
expired token, and never a retry after a refused login (the account locks after too many tries).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import ssl
import uuid
from collections.abc import Awaitable, Callable
from importlib import resources
from typing import Any
from urllib.parse import urlsplit

import httpx

from mcp_kit import callcount
from mcp_kit.logging_setup import register_secrets
from mcp_kit.pacing import Pacer
from mcp_kit.trace import ApiTrace

from . import __version__, endpoints
from .config import Settings
from .errors import (
    AuthError,
    CloudError,
    DeviceOfflineError,
    MfaRequiredError,
    PortalUnavailableError,
    UnexpectedResponseError,
)
from .signing import signing_headers

log = logging.getLogger("tapo_mcp.cloud")
API_LOGGER = "tapo_mcp.cloud.api"

USER_AGENT = f"tapo-mcp/{__version__} (unofficial; personal use)"
RETRY_DELAYS = (0.5, 1.5)  # two retries on network errors and 5xx, reads only
RATE_LIMIT_DELAYS = (2.0, 5.0, 10.0)  # HTTP 429: the request was not taken into account
MAX_RETRY_AFTER = 30.0
_RETRY_STATUS = {500, 502, 503, 504}

Sleep = Callable[[float], Awaitable[None]]


def tplink_ssl_context() -> ssl.SSLContext:
    """The system roots plus TP-Link's private CAs (the cloud's chain is not publicly trusted)."""
    context = ssl.create_default_context()
    with resources.as_file(resources.files("tapo_mcp") / "certs" / "tplink-ca.pem") as path:
        context.load_verify_locations(cafile=str(path))
    return context


# What a plug's answer says about where it is and how it is connected: never traced, even in
# `bodies` mode. The answer travels as a JSON string inside JSON, so quotes may be escaped.
_SENSITIVE = re.compile(
    r'(\\*"(?:mac|deviceId|deviceMac|bssid|ip|ssid|latitude|longitude|lat|lon)\\*"\s*:\s*)'
    r'(\\*"[^"\\]*\\*"|-?\d+(?:\.\d+)?)'
)


class TapoTrace(ApiTrace):
    """The cloud puts the session token in the query string: traces show the path only, and the
    plug's address, position and network are blanked in the bodies."""

    def path_of(self, request: httpx.Request) -> str:
        return request.url.path.lstrip("/") or "/"

    def _bodies(self, request: httpx.Request, response: httpx.Response) -> str:
        return _SENSITIVE.sub(r'\1"***"', super()._bodies(request, response))


def check_cloud_url(url: str) -> str:
    """Only https addresses on the TP-Link cloud domain may receive a token."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    domain = endpoints.TRUSTED_DOMAIN
    if parts.scheme != "https" or not (host == domain or host.endswith("." + domain)):
        raise PortalUnavailableError("adresse du nuage inattendue : rien n'a été envoyé")
    return url.rstrip("/")


def _error_code(value: Any) -> int | None:
    try:
        return int(value)
    except TypeError, ValueError:
        return None


class TapoClient:
    """Async client. One request at a time; lazy login; one renewal on an expired token."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
        pacing_sleep: Sleep = asyncio.sleep,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        self._settings = settings
        self._sleep = sleep
        self._trace = TapoTrace(
            "https://x/",
            settings.trace_api,
            settings.trace_api_chars,
            logger_name=API_LOGGER,
            secret_path_prefixes=endpoints.SECRET_PATHS,
        )
        self._pacer = Pacer(settings.min_request_interval_ms / 1000, sleep=pacing_sleep)
        trace_hooks = self._trace.hooks()
        hooks = {
            "request": [self._pacer.on_request, _count_request, *trace_hooks.get("request", [])],
            "response": trace_hooks.get("response", []),
        }
        self._http = httpx.AsyncClient(
            event_hooks=hooks,
            timeout=httpx.Timeout(30.0, connect=10.0),
            headers={
                "User-Agent": USER_AGENT,
                "Content-Type": "application/json;charset=UTF-8",
                "Accept": "application/json",
            },
            transport=transport,
            verify=ssl_context if ssl_context is not None else tplink_ssl_context(),
        )
        self._lock = asyncio.Lock()
        self._term_id = str(uuid.uuid4())  # identifies this process to the cloud, never stored
        self._token: str | None = None
        self._refresh_token: str | None = None
        self._regional_url: str | None = None

    # --- public API ------------------------------------------------------------------------

    async def device_list(self) -> Any:
        """`result` of getDeviceList."""
        return await self._call(endpoints.ROOT, endpoints.device_list_body(), "getDeviceList")

    async def passthrough(
        self, device_id: str, method: str, params: dict[str, Any] | None = None, *, write: bool
    ) -> Any:
        """Send one command to the plug. Returns the plug's own `result` (may be None).

        Raises DeviceOfflineError when the cloud cannot reach the plug, and CloudError when the
        cloud accepted the request but the plug answered with an error of its own.
        """
        result = await self._call(
            endpoints.PASSTHROUGH,
            endpoints.passthrough_body(device_id, method, params),
            method,
            retry=not write,
        )
        data = result.get("responseData") if isinstance(result, dict) else None
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except ValueError:
                raise UnexpectedResponseError(method, "responseData") from None
        if not isinstance(data, dict):
            raise UnexpectedResponseError(method, "responseData")
        code = _error_code(data.get("error_code", 0))
        if code is None:
            raise UnexpectedResponseError(method, "error_code")
        if code == endpoints.DEVICE_OFFLINE:
            raise DeviceOfflineError
        if code != endpoints.OK:
            raise CloudError(method, code, "refusé par la prise")
        return data.get("result")

    async def aclose(self) -> None:
        self._token = self._refresh_token = None
        with contextlib.suppress(Exception):
            await self._http.aclose()

    # --- internals -------------------------------------------------------------------------

    async def _call(
        self, path: str, body: dict[str, Any], method: str, *, retry: bool = True
    ) -> Any:
        """Signed POST to the regional server. Returns `result`."""
        async with self._lock:
            if self._token is None:
                await self._login()
            answer = await self._post(self._regional(), path, body, token=self._token, retry=retry)
            code = _error_code(answer.get("error_code"))
            if code == endpoints.TOKEN_EXPIRED:
                await self._renew()
                answer = await self._post(
                    self._regional(), path, body, token=self._token, retry=retry
                )
                code = _error_code(answer.get("error_code"))
            return self._result(method, answer, code)

    def _regional(self) -> str:
        assert self._regional_url is not None
        return self._regional_url

    def _result(self, method: str, answer: dict[str, Any], code: int | None) -> Any:
        if code == endpoints.OK:
            return answer.get("result")
        if code == endpoints.DEVICE_OFFLINE:
            raise DeviceOfflineError
        if code in (endpoints.TOKEN_EXPIRED, endpoints.REFRESH_EXPIRED):
            raise AuthError("Session TP-Link refusée après renouvellement")
        if code is None:
            raise UnexpectedResponseError(method, "error_code")
        raise CloudError(method, code, str(answer.get("msg") or ""))

    async def _post(
        self,
        base_url: str,
        path: str,
        body: dict[str, Any],
        *,
        token: str | None,
        retry: bool,
    ) -> dict[str, Any]:
        content = json.dumps(body).encode()
        url = base_url if path == endpoints.ROOT else base_url + path
        headers = signing_headers(
            content,
            path,
            access_key=endpoints.ACCESS_KEY,
            secret_key=endpoints.SECRET_KEY,
            timestamp=endpoints.SIGNING_TIMESTAMP,
        )
        delays = RETRY_DELAYS if retry else ()
        attempt = 0  # network errors and 5xx (reads only)
        limited = 0  # HTTP 429
        while True:
            try:
                response = await self._http.post(
                    url,
                    content=content,
                    params=endpoints.query_params(self._term_id, token),
                    headers=headers,
                )
            except httpx.TransportError as exc:
                self._trace.failed("POST", path, None, exc)
                if attempt < len(delays):
                    await self._sleep(delays[attempt])
                    attempt += 1
                    continue
                raise PortalUnavailableError(type(exc).__name__) from exc
            if response.status_code == 429 and limited < len(RATE_LIMIT_DELAYS):
                delay = _retry_after(response) or RATE_LIMIT_DELAYS[limited]
                log.info("rate limited by the cloud, waiting %.0f s", delay)
                await self._sleep(delay)
                limited += 1
                continue
            if response.status_code in _RETRY_STATUS and attempt < len(delays):
                await self._sleep(delays[attempt])
                attempt += 1
                continue
            return self._decode(response)

    @staticmethod
    def _decode(response: httpx.Response) -> dict[str, Any]:
        if response.status_code != 200:
            raise PortalUnavailableError(f"HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError:
            raise PortalUnavailableError("réponse illisible") from None
        if not isinstance(data, dict):
            raise PortalUnavailableError("réponse inattendue")
        return data

    async def _login(self) -> None:
        s = self._settings
        entry = check_cloud_url(s.entry_url)
        status = await self._post(
            entry,
            endpoints.ACCOUNT_STATUS,
            endpoints.account_status_body(s.user),
            token=None,
            retry=False,
        )
        regional = entry
        if _error_code(status.get("error_code")) == endpoints.OK:
            found = (status.get("result") or {}).get("appServerUrl")
            if isinstance(found, str) and found:
                regional = check_cloud_url(found)
        answer = await self._post(
            regional,
            endpoints.LOGIN,
            endpoints.login_body(s.user, s.password, self._term_id),
            token=None,
            retry=False,
        )
        result = answer.get("result") if isinstance(answer.get("result"), dict) else {}
        # The failure may be inside `result` (as a string or an int) with an outer code of 0.
        code = _error_code(answer.get("error_code"))
        if code == endpoints.OK:
            inner = _error_code(result.get("errorCode", 0))
            code = inner if inner is not None else endpoints.OK
        self._raise_login_error(code)
        token = result.get("token")
        if not isinstance(token, str) or not token:
            raise UnexpectedResponseError("login", "token")
        refresh = result.get("refreshToken")
        register_secrets(token)
        if isinstance(refresh, str) and refresh:
            register_secrets(refresh)
            self._refresh_token = refresh
        self._token = token
        self._regional_url = regional
        log.info("logged in")

    @staticmethod
    def _raise_login_error(code: int | None) -> None:
        if code == endpoints.OK:
            return
        if code == endpoints.MFA_REQUIRED:
            raise MfaRequiredError
        if code == endpoints.WRONG_CREDENTIALS:
            raise AuthError("Connexion refusée par TP-Link (identifiants invalides ?)")
        if code == endpoints.ACCOUNT_LOCKED:
            raise AuthError(
                "Compte TP-Link verrouillé après trop d'essais : attendez avant de réessayer"
            )
        raise CloudError("login", code if code is not None else -1)

    async def _renew(self) -> None:
        """One renewal with the refresh token; a full login if there is none or it expired."""
        if self._refresh_token:
            answer = await self._post(
                self._regional(),
                endpoints.REFRESH,
                endpoints.refresh_body(self._refresh_token, self._term_id),
                token=None,
                retry=False,
            )
            result = answer.get("result") if isinstance(answer.get("result"), dict) else {}
            if _error_code(answer.get("error_code")) == endpoints.OK and result.get("token"):
                self._token = str(result["token"])
                register_secrets(self._token)
                new_refresh = result.get("refreshToken")
                if isinstance(new_refresh, str) and new_refresh:
                    register_secrets(new_refresh)
                    self._refresh_token = new_refresh
                return
        self._token = None
        await self._login()


def _retry_after(response: httpx.Response) -> float | None:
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
