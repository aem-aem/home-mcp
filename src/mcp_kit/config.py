"""Environment reading and the options every server shares (transport, trace, pacing...)."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

from .errors import ConfigError

TRUE = {"1", "true", "yes", "on"}
FALSE = {"0", "false", "no", "off", ""}
LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
TRANSPORTS = ("stdio", "streamable-http")
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
MIN_TOKEN_LENGTH = 16
TRACE_API_MODES = ("off", "calls", "bodies")
DEFAULT_TRACE_API = "off"
DEFAULT_TRACE_API_CHARS = 500
DEFAULT_MIN_REQUEST_INTERVAL_MS = 250


def parse_bool(name: str, raw: str | None, default: bool) -> bool:
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in TRUE:
        return True
    if value in FALSE:
        return False
    raise ConfigError(f"{name} doit valoir true ou false")


Getter = Callable[[str], str | None]


def make_getter(
    environ: Mapping[str, str] | None,
    env_file: str | os.PathLike[str] | None,
    env_file_var: str,
) -> Getter:
    """`get(name)`: the process environment wins over the .env file (empty counts as unset)."""
    env = os.environ if environ is None else environ
    file_path = env_file or env.get(env_file_var) or ".env"
    file_values: dict[str, str | None] = {}
    if Path(file_path).is_file():
        file_values = dict(dotenv_values(file_path))

    def get(name: str) -> str | None:
        value = env.get(name)
        if value is None or value == "":
            value = file_values.get(name)
        return value

    return get


@dataclass(frozen=True)
class ServeOptions:
    """What every server shares. Variables are `<prefix>_LOG_LEVEL`, `<prefix>_MCP_*`, etc."""

    log_level: str = "INFO"
    transport: str = "stdio"
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    # Bearer token that HTTP clients must present. Hidden from repr like every secret.
    mcp_token: str | None = field(default=None, repr=False)
    allowed_hosts: tuple[str, ...] = ()
    trace_api: str = DEFAULT_TRACE_API
    trace_api_chars: int = DEFAULT_TRACE_API_CHARS
    min_request_interval_ms: int = DEFAULT_MIN_REQUEST_INTERVAL_MS


def read_serve_options(get: Getter, prefix: str) -> ServeOptions:
    """Read and validate the shared options. Raises ConfigError naming the variable only."""
    level = (get(f"{prefix}_LOG_LEVEL") or "INFO").strip().upper()
    if level not in LEVELS:
        raise ConfigError(f"{prefix}_LOG_LEVEL invalide")

    transport = (get(f"{prefix}_MCP_TRANSPORT") or "stdio").strip().lower()
    if transport not in TRANSPORTS:
        raise ConfigError(f"{prefix}_MCP_TRANSPORT doit valoir l'une de : {', '.join(TRANSPORTS)}")

    host = (get(f"{prefix}_MCP_HOST") or DEFAULT_HOST).strip()
    port_raw = (get(f"{prefix}_MCP_PORT") or str(DEFAULT_PORT)).strip()
    if not port_raw.isdigit() or not 1 <= int(port_raw) <= 65535:
        raise ConfigError(f"{prefix}_MCP_PORT doit être un nombre entre 1 et 65535")

    token = (get(f"{prefix}_MCP_TOKEN") or "").strip() or None
    if token is not None and len(token) < MIN_TOKEN_LENGTH:
        raise ConfigError(f"{prefix}_MCP_TOKEN doit faire au moins {MIN_TOKEN_LENGTH} caractères")

    trace_api = (get(f"{prefix}_TRACE_API") or DEFAULT_TRACE_API).strip().lower()
    if trace_api not in TRACE_API_MODES:
        raise ConfigError(f"{prefix}_TRACE_API doit valoir l'une de : {', '.join(TRACE_API_MODES)}")
    chars_raw = (get(f"{prefix}_TRACE_API_CHARS") or str(DEFAULT_TRACE_API_CHARS)).strip()
    if not chars_raw.isdigit():
        raise ConfigError(f"{prefix}_TRACE_API_CHARS doit être un nombre entier positif ou nul")

    interval_raw = (
        get(f"{prefix}_MIN_REQUEST_INTERVAL_MS") or str(DEFAULT_MIN_REQUEST_INTERVAL_MS)
    ).strip()
    if not interval_raw.isdigit() or int(interval_raw) > 10_000:
        raise ConfigError(f"{prefix}_MIN_REQUEST_INTERVAL_MS doit être un entier de 0 à 10000")

    allowed = tuple(
        h.strip() for h in (get(f"{prefix}_MCP_ALLOWED_HOSTS") or "").split(",") if h.strip()
    )
    return ServeOptions(
        log_level=level,
        transport=transport,
        host=host,
        port=int(port_raw),
        mcp_token=token,
        allowed_hosts=allowed,
        trace_api=trace_api,
        trace_api_chars=int(chars_raw),
        min_request_interval_ms=int(interval_raw),
    )
