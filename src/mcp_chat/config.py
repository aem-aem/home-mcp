"""Settings for mcp-chat. Priority: command line > environment > .env file > default."""

from __future__ import annotations

import os
import re
import shlex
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
# A reply that sums up two devices, or a model that reasons before answering, needs room.
DEFAULT_MAX_TOKENS = 4000


class ChatConfigError(Exception):
    """Invalid or missing configuration. Names the setting, never its value."""


@dataclass(frozen=True)
class McpServer:
    """One MCP server to connect to: an HTTP URL, or a command started by the agent (stdio).

    For an HTTP server `token_env` names the variable (never the value) that holds its token.
    """

    url: str = ""
    token_env: str = DEFAULT_TOKEN_ENV
    token: str | None = field(default=None, repr=False)
    # The name of the server (`NAME=URL`, `NAME=COMMAND`). If two servers have a tool of the same
    # name, the agent calls them `<name>_<tool>`; prompts can say `{{tool:<name>:<tool>}}`.
    name: str | None = None
    # A server started by the agent and spoken to on its standard input and output.
    command: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        """How the server is named in messages: its name, else its URL, else its command."""
        return self.name or self.url or f"{Path(self.command[0]).name} (stdio)"


@dataclass(frozen=True)
class ChatSettings:
    # The first HTTP server ("" when there is none); the other servers are in `extra_mcp_servers`.
    mcp_url: str
    llm_base_url: str
    llm_model: str
    # Secrets are excluded from repr so they can not leak through logging.
    llm_api_key: str = field(repr=False)
    mcp_token: str | None = field(default=None, repr=False)
    mcp_token_env: str = DEFAULT_TOKEN_ENV
    mcp_name: str | None = None
    prompt_file: Path | None = None
    approval: str = DEFAULT_APPROVAL
    temperature: float = DEFAULT_TEMPERATURE
    max_tokens: int = DEFAULT_MAX_TOKENS
    read_only: bool = False
    timezone: tzinfo = field(default_factory=lambda: _local_tz())
    extra_mcp_servers: tuple[McpServer, ...] = ()
    # Where the messages of the stdio servers go: a file ("-" or None: this terminal's stderr).
    mcp_log: str | None = None

    @property
    def servers(self) -> tuple[McpServer, ...]:
        """Every MCP server to connect to, the first HTTP one first."""
        if not self.mcp_url:
            return self.extra_mcp_servers
        first = McpServer(self.mcp_url, self.mcp_token_env, self.mcp_token, self.mcp_name)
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


_NAMED = re.compile(r"^([A-Za-z][A-Za-z0-9_]*)=(https?://.*)$")
_NAMED_COMMAND = re.compile(r"^([A-Za-z][A-Za-z0-9_]*)=(\S.*)$")


def _parse_commands(entries: list[str]) -> list[McpServer]:
    """`[NAME=]COMMAND ARGS...` entries: servers the agent starts itself (stdio)."""
    servers = []
    for entry in entries:
        name = None
        match = _NAMED_COMMAND.match(entry.strip())
        if match:
            name, entry = match.group(1), match.group(2)
        try:
            command = tuple(shlex.split(entry))
        except ValueError:
            raise ChatConfigError("--mcp-command : guillemets non fermés") from None
        if not command:
            raise ChatConfigError("--mcp-command : commande vide")
        servers.append(McpServer(command=command, name=name))
    return servers


def _parse_servers(
    raw: str, default_token_env: str, from_env: Callable[[str], str | None]
) -> list[McpServer]:
    """`[NAME=]URL[,VARIABLE]` entries separated by spaces. The token is read from VARIABLE."""
    servers = []
    for entry in raw.split():
        name = None
        match = _NAMED.match(entry)
        if match:
            name, entry = match.group(1), match.group(2)
        url, _, variable = entry.partition(",")
        variable = (variable or default_token_env).strip()
        if not variable.replace("_", "").isalnum():
            raise ChatConfigError(
                "Le nom de la variable du jeton doit être un nom de variable (lettres, chiffres, _)"
            )
        servers.append(
            McpServer(_http_url("L'URL du serveur MCP", url), variable, from_env(variable), name)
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

    commands = [str(c) for c in (given.get("mcp_command") or [])]
    # Command line over environment: servers named with --mcp-command replace the MCP_URL of the
    # environment or of .env (it would otherwise add a server that is not running).
    mcp_url = (pick("mcp_url") if commands else pick("mcp_url", "MCP_URL")) or ""
    if not mcp_url.strip() and not commands:
        raise ChatConfigError(
            "URL ou commande du serveur MCP manquante (--mcp-url ou MCP_URL pour un serveur HTTP, "
            "--mcp-command pour un serveur lancé par l'agent)"
        )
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
    http_servers = _parse_servers(mcp_url, token_env, from_env)
    first, *others = http_servers or [McpServer()]
    stdio_servers = _parse_commands(commands)
    names = [s.name for s in (*http_servers, *stdio_servers) if s.name]
    for name in names:
        if names.count(name) > 1:
            raise ChatConfigError(f"Deux serveurs MCP portent le même nom : {name}")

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
        except ZoneInfoNotFoundError, ValueError:
            raise ChatConfigError("--timezone n'est pas un fuseau horaire valide") from None
    else:
        tz = _local_tz()

    prompt = pick("system_prompt_file", "AGENT_PROMPT_FILE")
    return ChatSettings(
        mcp_url=first.url,  # "" when every server is started by the agent
        llm_base_url=_http_url("L'URL du LLM", base_url),
        llm_model=model.strip(),
        llm_api_key=api_key,
        mcp_token=first.token,
        mcp_token_env=first.token_env,
        mcp_name=first.name,
        extra_mcp_servers=(*others, *stdio_servers),
        mcp_log=pick("mcp_log"),
        prompt_file=Path(prompt).expanduser() if prompt else None,
        approval=approval,
        temperature=temperature,
        max_tokens=max_tokens,
        read_only=bool(given.get("read_only", False)),
        timezone=tz,
    )
