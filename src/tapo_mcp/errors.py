"""Error hierarchy. Messages are safe to show to the assistant: no secrets, no headers."""

from __future__ import annotations

from mcp_kit.errors import ConfigError, ServerError  # noqa: F401 - ConfigError is re-exported

TapoError = ServerError


class AuthError(TapoError):
    """TP-Link refused the credentials, locked the account, or refused the session."""


class MfaRequiredError(AuthError):
    """The account asks for an e-mail verification code, which this version does not handle."""

    def __init__(self) -> None:
        super().__init__(
            "Compte TP-Link avec vérification par e-mail : non pris en charge dans cette version"
        )


class ValidationError(TapoError):
    """Invalid tool input, detected before any cloud call."""


class DeviceSelectionError(TapoError):
    """The plug could not be chosen (none, several, or a name that matches nothing)."""


class DeviceOfflineError(TapoError):
    """The cloud knows the plug but cannot reach it (error -20571)."""

    def __init__(self) -> None:
        super().__init__(
            "La prise est hors ligne : le nuage TP-Link ne peut pas la joindre "
            "(alimentation, Wi-Fi ?)"
        )


class UnexpectedResponseError(TapoError):
    def __init__(self, method: str, field: str) -> None:
        super().__init__(f"Réponse inattendue de {method} : champ {field!r} manquant ou invalide")
        self.method = method
        self.field = field


class CloudError(TapoError):
    """The cloud or the plug answered with an error code."""

    def __init__(self, method: str, code: int, message: str = "") -> None:
        detail = f" : {message}" if message else ""
        super().__init__(f"TP-Link a refusé {method} (code {code}){detail}")
        self.code = code


class PortalUnavailableError(TapoError):
    def __init__(self, detail: str = "") -> None:
        suffix = f" ({detail})" if detail else ""
        super().__init__(f"Nuage TP-Link indisponible, réessayez plus tard{suffix}")
