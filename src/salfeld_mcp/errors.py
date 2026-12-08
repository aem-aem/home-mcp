"""Error hierarchy. Messages are safe to show to the assistant: no secrets, no headers."""

from __future__ import annotations

from mcp_kit.errors import ConfigError, ServerError  # noqa: F401 - ConfigError is re-exported

# The base classes live in the shared kit: a ConfigError raised there (HTTP exposure rule) is the
# same class the Salfeld server catches, and `SalfeldError` catches every error shown to the client.
SalfeldError = ServerError


class AuthError(SalfeldError):
    """The portal refused the credentials or the session."""


class MfaRequiredError(AuthError):
    """The account has two-factor authentication, which v1 does not support."""

    def __init__(self) -> None:
        super().__init__("Compte avec authentification à deux facteurs : non pris en charge")


class DeviceNotFoundError(SalfeldError):
    def __init__(self, query: str, available: list[str]) -> None:
        names = ", ".join(available) or "aucun"
        super().__init__(f"Appareil introuvable : {query!r}. Appareils disponibles : {names}")


class AmbiguousDeviceError(SalfeldError):
    def __init__(self, query: str | None, candidates: list[str]) -> None:
        what = "Précisez l'argument device" if query is None else f"Nom ambigu : {query!r}"
        super().__init__(f"{what}. Candidats : {', '.join(candidates)}")


class UnsupportedDeviceError(SalfeldError):
    def __init__(self, name: str) -> None:
        super().__init__(f"{name} : type d'appareil non pris en charge dans cette version")


class ValidationError(SalfeldError):
    """Invalid tool input, detected before any portal call."""


class UnexpectedResponseError(SalfeldError):
    def __init__(self, endpoint: str, field: str) -> None:
        super().__init__(f"Réponse inattendue de {endpoint} : champ {field!r} manquant ou invalide")
        self.endpoint = endpoint
        self.field = field


class PortalUnavailableError(SalfeldError):
    def __init__(self, detail: str = "") -> None:
        suffix = f" ({detail})" if detail else ""
        super().__init__(f"Portail indisponible, réessayez plus tard{suffix}")
