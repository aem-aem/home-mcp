"""Error hierarchy. Messages are safe to show to the assistant: no secrets, no headers."""

from __future__ import annotations

from mcp_kit.errors import ConfigError, ServerError  # noqa: F401 - ConfigError is re-exported

AristonError = ServerError


class AuthError(AristonError):
    """The portal refused the credentials or the session."""


class ValidationError(AristonError):
    """Invalid tool input, detected before any portal call."""


class GatewayError(AristonError):
    """The installation (gateway) could not be chosen."""


class UnexpectedResponseError(AristonError):
    def __init__(self, endpoint: str, field: str) -> None:
        super().__init__(f"Réponse inattendue de {endpoint} : champ {field!r} manquant ou invalide")
        self.endpoint = endpoint
        self.field = field


class PortalUnavailableError(AristonError):
    def __init__(self, detail: str = "") -> None:
        suffix = f" ({detail})" if detail else ""
        super().__init__(f"Portail Ariston indisponible, réessayez plus tard{suffix}")


class PartialWriteError(AristonError):
    """The first write was applied, the second was not: say exactly what state we are in."""
