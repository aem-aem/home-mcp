"""Streamable HTTP serving: bearer-token protection around the MCP application."""

from __future__ import annotations

import hmac
import ipaddress
import logging
from typing import Any, Protocol

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from .errors import ConfigError

log = logging.getLogger("mcp_kit.http")


class HttpSettings(Protocol):
    host: str
    port: int
    mcp_token: str | None
    allowed_hosts: tuple[str, ...]


MCP_PATH = "/mcp"
_LOOPBACK_NAMES = {"localhost"}


def is_loopback(host: str) -> bool:
    """True for localhost and for loopback IP addresses (127.0.0.0/8, ::1)."""
    name = host.strip().strip("[]").lower()
    if name in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def check_exposure(settings: HttpSettings, *, token_env: str) -> list[str]:
    """Refuse to expose the server without a token; return warnings for the remaining cases.

    A server that can act on a real device must not listen on the network unauthenticated.
    `token_env` is the name of the variable that holds the token (shown in the messages).
    """
    if not is_loopback(settings.host) and not settings.mcp_token:
        raise ConfigError(
            f"{token_env} est obligatoire pour écouter sur {settings.host} "
            "(hors boucle locale) : sans jeton, n'importe qui sur le réseau pourrait "
            "piloter l'appareil"
        )
    warnings = []
    if not settings.mcp_token:
        warnings.append(
            f"aucun jeton ({token_env}) : tout programme de cette machine peut appeler le serveur"
        )
    return warnings


class BearerAuthMiddleware:
    """Pure ASGI middleware: HTTP requests need `Authorization: Bearer <token>`, else 401."""

    def __init__(self, app: Any, token: str) -> None:
        self._app = app
        self._token = token.encode()

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":  # lifespan (and anything else) passes through
            await self._app(scope, receive, send)
            return
        if self._authorised(scope):
            await self._app(scope, receive, send)
            return
        body = b'{"error":"unauthorized"}'
        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"www-authenticate", b"Bearer"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})

    def _authorised(self, scope: Any) -> bool:
        for name, value in scope.get("headers", []):
            if name.lower() == b"authorization":
                scheme, _, presented = value.partition(b" ")
                # Constant-time comparison; the scheme is public so it can be checked normally.
                return scheme.lower() == b"bearer" and hmac.compare_digest(
                    presented.strip(), self._token
                )
        return False


def build_http_app(server: MCPServer, settings: HttpSettings) -> Any:
    """The ASGI application: MCP over Streamable HTTP at /mcp, token-protected when set."""
    security = None
    if not is_loopback(settings.host):
        # A token is mandatory here (check_exposure), so it is the access control; the Host
        # header allow-list only applies if the user gave one.
        security = TransportSecuritySettings(
            enable_dns_rebinding_protection=bool(settings.allowed_hosts),
            allowed_hosts=list(settings.allowed_hosts),
        )
    app = server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        stateless_http=True,  # no per-client state: the portal session lives in the process
        transport_security=security,
        host=settings.host,
    )
    if settings.mcp_token:
        app = BearerAuthMiddleware(app, settings.mcp_token)
    return app


def serve_http(server: MCPServer, settings: HttpSettings, *, token_env: str) -> None:
    import uvicorn

    for warning in check_exposure(settings, token_env=token_env):
        log.warning(warning)
    app = build_http_app(server, settings)
    log.info("listening on http://%s:%d%s", settings.host, settings.port, MCP_PATH)
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="warning")
