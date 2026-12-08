"""Runtime settings, read from the environment and an optional .env file."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mcp_kit import config as _kit
from mcp_kit.config import (  # noqa: F401 - re-exported
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_TRACE_API,
    DEFAULT_TRACE_API_CHARS,
    MIN_TOKEN_LENGTH,
    TRACE_API_MODES,
    TRANSPORTS,
    parse_bool,
)

from .errors import ConfigError

DEFAULT_BASE_URL = "https://portal.salfeld.net/api/"
DEFAULT_AUDIT_LOG = "~/.local/state/salfeld-mcp/audit.jsonl"
DEFAULT_MIN_REQUEST_INTERVAL_MS = _kit.DEFAULT_MIN_REQUEST_INTERVAL_MS
DEFAULT_DEVICE_CACHE_SECONDS = 60


@dataclass(frozen=True)
class Settings:
    # Secrets are excluded from repr so they can never leak through logging.
    email: str = field(repr=False)
    password: str = field(repr=False)
    base_url: str = DEFAULT_BASE_URL
    timezone: tzinfo = field(default_factory=lambda: _local_tz())
    read_only: bool = False
    audit_log: Path = field(default_factory=lambda: Path(DEFAULT_AUDIT_LOG).expanduser())
    log_level: str = "INFO"
    transport: str = "stdio"
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    # Bearer token that HTTP clients must present. Hidden from repr like the other secrets.
    mcp_token: str | None = field(default=None, repr=False)
    allowed_hosts: tuple[str, ...] = ()
    # One log line per call to the Salfeld portal: off (default), calls or bodies.
    # Switched on with --trace / --trace-bodies or SALFELD_TRACE_API.
    trace_api: str = DEFAULT_TRACE_API
    trace_api_chars: int = DEFAULT_TRACE_API_CHARS
    # Minimum delay between two requests to the portal (0 = none): keeps bursts under its limit.
    min_request_interval_ms: int = DEFAULT_MIN_REQUEST_INTERVAL_MS
    # How long the device list may be reused between tool calls (0 = read it every time).
    device_cache_seconds: int = DEFAULT_DEVICE_CACHE_SECONDS

    @property
    def secrets(self) -> tuple[str, ...]:
        return tuple(s for s in (self.email, self.password, self.mcp_token) if s)


def _local_tz() -> tzinfo:
    tz = datetime.now().astimezone().tzinfo
    assert tz is not None
    return tz


def load_settings(
    environ: Mapping[str, str] | None = None,
    env_file: str | os.PathLike[str] | None = None,
) -> Settings:
    """Build Settings. Process environment wins over the .env file.

    Raises ConfigError naming the offending variable, never its value.
    """
    get = _kit.make_getter(environ, env_file, "SALFELD_ENV_FILE")

    email = (get("SALFELD_EMAIL") or "").strip()
    password = get("SALFELD_PASSWORD") or ""
    if not email:
        raise ConfigError("Variable SALFELD_EMAIL manquante")
    if not password:
        raise ConfigError("Variable SALFELD_PASSWORD manquante")

    tz: tzinfo
    tz_name = get("SALFELD_TIMEZONE")
    if tz_name:
        try:
            tz = ZoneInfo(tz_name.strip())
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ConfigError("SALFELD_TIMEZONE n'est pas un fuseau horaire valide") from exc
    else:
        tz = _local_tz()

    opts = _kit.read_serve_options(get, "SALFELD")

    base_url = (get("SALFELD_BASE_URL") or DEFAULT_BASE_URL).strip()
    if not base_url.endswith("/"):
        base_url += "/"

    cache_raw = (get("SALFELD_DEVICE_CACHE_SECONDS") or str(DEFAULT_DEVICE_CACHE_SECONDS)).strip()
    if not cache_raw.isdigit() or int(cache_raw) > 3600:
        raise ConfigError("SALFELD_DEVICE_CACHE_SECONDS doit être un entier de 0 à 3600")

    return Settings(
        email=email,
        password=password,
        base_url=base_url,
        timezone=tz,
        read_only=parse_bool("SALFELD_READ_ONLY", get("SALFELD_READ_ONLY"), False),
        audit_log=Path(get("SALFELD_AUDIT_LOG") or DEFAULT_AUDIT_LOG).expanduser(),
        log_level=opts.log_level,
        transport=opts.transport,
        host=opts.host,
        port=opts.port,
        mcp_token=opts.mcp_token,
        allowed_hosts=opts.allowed_hosts,
        trace_api=opts.trace_api,
        trace_api_chars=opts.trace_api_chars,
        min_request_interval_ms=opts.min_request_interval_ms,
        device_cache_seconds=int(cache_raw),
    )
