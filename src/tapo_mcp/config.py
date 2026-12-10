"""Runtime settings, read from the environment and an optional .env file."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mcp_kit import config as _kit
from mcp_kit.config import ServeOptions, parse_bool

from . import endpoints
from .errors import ConfigError

DEFAULT_AUDIT_LOG = "~/.local/state/tapo-mcp/audit.jsonl"
ENV_PREFIX = "TAPO"


def _local_tz() -> tzinfo:
    tz = datetime.now().astimezone().tzinfo
    assert tz is not None
    return tz


@dataclass(frozen=True, kw_only=True)
class Settings(ServeOptions):
    # Secrets are excluded from repr so they can never leak through logging.
    user: str = field(repr=False)
    password: str = field(repr=False)
    device: str | None = None  # name or id of the plug; optional when the account has one plug
    entry_url: str = endpoints.ENTRY_URL
    timezone: tzinfo = field(default_factory=_local_tz)
    read_only: bool = False
    audit_log: Path = field(default_factory=lambda: Path(DEFAULT_AUDIT_LOG).expanduser())

    @property
    def secrets(self) -> tuple[str, ...]:
        return tuple(s for s in (self.user, self.password, self.mcp_token) if s)


def load_settings(
    environ: Mapping[str, str] | None = None,
    env_file: str | os.PathLike[str] | None = None,
) -> Settings:
    """Build Settings. Process environment wins over the .env file.

    Raises ConfigError naming the offending variable, never its value.
    """
    get = _kit.make_getter(environ, env_file, "TAPO_ENV_FILE")
    user = (get("TAPO_USER") or "").strip()
    password = get("TAPO_PASSWORD") or ""
    if not user:
        raise ConfigError("Variable TAPO_USER manquante")
    if not password:
        raise ConfigError("Variable TAPO_PASSWORD manquante")

    tz: tzinfo
    tz_name = get("TAPO_TIMEZONE")
    if tz_name:
        try:
            tz = ZoneInfo(tz_name.strip())
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ConfigError("TAPO_TIMEZONE n'est pas un fuseau horaire valide") from exc
    else:
        tz = _local_tz()

    entry_url = (get("TAPO_BASE_URL") or endpoints.ENTRY_URL).strip().rstrip("/")
    opts = _kit.read_serve_options(get, ENV_PREFIX)
    return Settings(
        user=user,
        password=password,
        device=(get("TAPO_DEVICE") or "").strip() or None,
        entry_url=entry_url,
        timezone=tz,
        read_only=parse_bool("TAPO_READ_ONLY", get("TAPO_READ_ONLY"), False),
        audit_log=Path(get("TAPO_AUDIT_LOG") or DEFAULT_AUDIT_LOG).expanduser(),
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
