"""Runtime settings, read from the environment and an optional .env file."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from mcp_kit import config as _kit
from mcp_kit.config import ServeOptions, parse_bool

from .errors import ConfigError

DEFAULT_BASE_URL = "https://www.ariston-net.remotethermo.com/api/v2/"
DEFAULT_AUDIT_LOG = "~/.local/state/ariston-mcp/audit.jsonl"
ENV_PREFIX = "ARISTON"


@dataclass(frozen=True, kw_only=True)
class Settings(ServeOptions):
    # Secrets are excluded from repr so they can never leak through logging.
    user: str = field(repr=False)
    password: str = field(repr=False)
    gateway_id: str | None = field(default=None, repr=False)
    base_url: str = DEFAULT_BASE_URL
    read_only: bool = False
    audit_log: Path = field(default_factory=lambda: Path(DEFAULT_AUDIT_LOG).expanduser())

    @property
    def secrets(self) -> tuple[str, ...]:
        return tuple(s for s in (self.user, self.password, self.mcp_token, self.gateway_id) if s)


def load_settings(
    environ: Mapping[str, str] | None = None,
    env_file: str | os.PathLike[str] | None = None,
) -> Settings:
    """Build Settings. Process environment wins over the .env file.

    Raises ConfigError naming the offending variable, never its value.
    """
    get = _kit.make_getter(environ, env_file, "ARISTON_ENV_FILE")
    user = (get("ARISTON_USER") or "").strip()
    password = get("ARISTON_PASSWORD") or ""
    if not user:
        raise ConfigError("Variable ARISTON_USER manquante")
    if not password:
        raise ConfigError("Variable ARISTON_PASSWORD manquante")

    base_url = (get("ARISTON_BASE_URL") or DEFAULT_BASE_URL).strip()
    if not base_url.endswith("/"):
        base_url += "/"

    opts = _kit.read_serve_options(get, ENV_PREFIX)
    return Settings(
        user=user,
        password=password,
        gateway_id=(get("ARISTON_GATEWAY_ID") or "").strip() or None,
        base_url=base_url,
        read_only=parse_bool("ARISTON_READ_ONLY", get("ARISTON_READ_ONLY"), False),
        audit_log=Path(get("ARISTON_AUDIT_LOG") or DEFAULT_AUDIT_LOG).expanduser(),
        log_level=opts.log_level,
        transport=opts.transport,
        host=opts.host,
        port=opts.port,
        mcp_token=opts.mcp_token,
        allowed_hosts=opts.allowed_hosts,
        trace_api=opts.trace_api,
        trace_api_chars=opts.trace_api_chars,
        min_request_interval_ms=opts.min_request_interval_ms,
    )
