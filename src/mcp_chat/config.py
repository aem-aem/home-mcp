"""Settings for mcp-chat. Priority: command line > environment > .env file > default."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import dotenv_values

APPROVAL_POLICIES = ("writes", "confirm-flag", "none")
DEFAULT_APPROVAL = "writes"
DEFAULT_TOKEN_ENV = "MCP_TOKEN"
DEFAULT_TEMPERATURE = 0.2
DEFAULT_MAX_TOKENS = 1000


class ChatConfigError(Exception):
    """Invalid or missing configuration. Names the setting, never its value."""


@dataclass(frozen=True)
class McpServer:
    """One MCP server to connect to, and the variable (never the value) holding its token."""

    url: str
    token_env: str = DEFAULT_TOKEN_ENV
    token: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class ChatSettings:
    # The first MCP server; the other ones, if any, are in `extra_mcp_servers`.
    mcp_url: str
    llm_base_url: str
    llm_model: str
    # Secrets are excluded from repr so they can not leak through logging.
    llm_api_key: str = field(repr=False)
    mcp_token: str | None = field(default=None, repr=False)
    mcp_token_env: str = DEFAULT_TOKEN_ENV
    prompt_file: Path | None = None
    approval: str = DEFAULT_APPROVAL
    temperature: float = DEFAULT_TEMPERATURE
    max_tokens: int = DEFAULT_MAX_TOKENS
    read_only: bool = False
    timezone: tzinfo = field(default_factory=lambda: _local_tz())
    extra_mcp_servers: tuple[McpServer, ...] = ()

    @property
    def servers(self) -> tuple[McpServer, ...]:
        """Every MCP server to connect to, the first one first."""
        first = McpServer(self.mcp_url, self.mcp_token_env, self.mcp_token)
        return (first, *self.extra_mcp_servers)

    @property
    def secrets(self) -> tuple[str, ...]:
        return tuple(s for s in (self.llm_api_key, *(m.token for m in self.servers)) if s)


def _local_tz() -> tzinfo:
    tz = datetime.now().astimezone().tzinfo
    assert tz is not None
    return tz


def _http_url(name: str, value: str) -> str:
    value = value.strip()
    if not value.startswith(("http://", "https://")):
        raise ChatConfigError(f"{name} doit commencer par http:// ou https://")
    return value


def _parse_servers(
    raw: str, default_token_env: str, from_env: Callable[[str], str | None]
) -> list[McpServer]:
    """`URL` or `URL,VARIABLE` entries separated by spaces. The token is read from its variable."""
    servers = []
    for entry in raw.split():
        url, _, variable = entry.partition(",")
        variable = (variable or default_token_env).strip()
        if not variable.replace("_", "").isalnum():
            raise ChatConfigError(
                "Le nom de la variable du jeton doit être un nom de variable (lettres, chiffres, _)"
            )
        servers.append(
            McpServer(_http_url("L'URL du serveur MCP", url), variable, from_env(variable))
        )
    return servers


def load_settings(
    overrides: Mapping[str, object] | None = None,
    environ: Mapping[str, str] | None = None,
    env_file: str | os.PathLike[str] | None = None,
) -> ChatSettings:
    """Build the settings. `overrides` holds command-line values (None means "not given")."""
    given = {k: v for k, v in (overrides or {}).items() if v is not None}
    env = os.environ if environ is None else environ
    file_path = env_file or ".env"
    file_values: dict[str, str | None] = {}
    if Path(file_path).is_file():
        file_values = dict(dotenv_values(file_path))

    def from_env(name: str) -> str | None:
        value = env.get(name)
        if value is None or value == "":
            value = file_values.get(name)
        return value if value not in (None, "") else None

    def pick(option: str, variable: str | None = None) -> str | None:
        if option in given:
            value = given[option]
            # A repeatable option (--mcp-url) arrives as a list: one entry per server.
            return " ".join(map(str, value)) if isinstance(value, list | tuple) else str(value)
        return from_env(variable) if variable else None

    mcp_url = pick("mcp_url", "MCP_URL")
    if not mcp_url or not mcp_url.strip():
        raise ChatConfigError("URL du serveur MCP manquante (--mcp-url ou MCP_URL)")
    base_url = pick("base_url", "LLM_BASE_URL")
    if not base_url:
        raise ChatConfigError("URL du LLM manquante (--base-url ou LLM_BASE_URL)")
    model = pick("model", "LLM_MODEL")
    if not model:
        raise ChatConfigError("Modèle manquant (--model ou LLM_MODEL)")
    # The API key is deliberately NOT a command-line option: it would end up in shell history.
    api_key = from_env("LLM_API_KEY")
    if not api_key:
        raise ChatConfigError("Clé d'API manquante (LLM_API_KEY, dans l'environnement ou .env)")

    token_env = (pick("mcp_token_env") or DEFAULT_TOKEN_ENV).strip()
    if not token_env.replace("_", "").isalnum():
        raise ChatConfigError("--mcp-token-env doit être un nom de variable (lettres, chiffres, _)")
    # The token itself is never an option, only its variable's name.
    servers = _parse_servers(mcp_url, token_env, from_env)
    first, *others = servers

    approval = (pick("approval", "AGENT_APPROVAL") or DEFAULT_APPROVAL).strip().lower()
    if approval not in APPROVAL_POLICIES:
        raise ChatConfigError(f"--approval doit valoir l'une de : {', '.join(APPROVAL_POLICIES)}")

    temperature_raw = pick("temperature", "LLM_TEMPERATURE")
    try:
        temperature = float(temperature_raw) if temperature_raw is not None else DEFAULT_TEMPERATURE
    except ValueError:
        raise ChatConfigError("--temperature doit être un nombre") from None
    if not 0 <= temperature <= 2:
        raise ChatConfigError("--temperature doit être compris entre 0 et 2")

    max_tokens_raw = pick("max_tokens", "LLM_MAX_TOKENS")
    try:
        max_tokens = int(max_tokens_raw) if max_tokens_raw is not None else DEFAULT_MAX_TOKENS
    except ValueError:
        raise ChatConfigError("--max-tokens doit être un nombre entier") from None
    if max_tokens < 1:
        raise ChatConfigError("--max-tokens doit être au moins 1")

    tz_name = pick("timezone", "AGENT_TIMEZONE")
    if tz_name:
        try:
            tz: tzinfo = ZoneInfo(tz_name.strip())
        except (ZoneInfoNotFoundError, ValueError):
            raise ChatConfigError("--timezone n'est pas un fuseau horaire valide") from None
    else:
        tz = _local_tz()

    prompt = pick("system_prompt_file", "AGENT_PROMPT_FILE")
    return ChatSettings(
        mcp_url=first.url,
        llm_base_url=_http_url("L'URL du LLM", base_url),
        llm_model=model.strip(),
        llm_api_key=api_key,
        mcp_token=first.token,
        mcp_token_env=first.token_env,
        extra_mcp_servers=tuple(others),
        prompt_file=Path(prompt).expanduser() if prompt else None,
        approval=approval,
        temperature=temperature,
        max_tokens=max_tokens,
        read_only=bool(given.get("read_only", False)),
        timezone=tz,
    )
