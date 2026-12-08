"""Logging to stderr only (stdout carries the MCP protocol) with secret masking."""

from __future__ import annotations

import logging
import sys
from collections.abc import Iterable

MASK = "***"
KIT_LOGGER = "mcp_kit"


class SecretFilter(logging.Filter):
    """Replace known secret values in every log record, including formatted args."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._secrets: set[str] = set()
        self.add(*secrets)

    def add(self, *secrets: str) -> None:
        for secret in secrets:
            if secret and len(secret) >= 3:
                self._secrets.add(secret)

    def redact(self, text: str) -> str:
        # Longest first so a secret containing another is fully masked.
        for secret in sorted(self._secrets, key=len, reverse=True):
            text = text.replace(secret, MASK)
        return text

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = self.redact(message)
        if redacted != message:
            record.msg = redacted
            record.args = None
        if record.exc_info or record.exc_text:
            # Tracebacks may embed request details; keep only the exception type.
            exc = record.exc_info[1] if record.exc_info else None
            record.exc_info = None
            record.exc_text = type(exc).__name__ if exc is not None else None
        return True


_filter = SecretFilter()


def register_secrets(*secrets: str) -> None:
    _filter.add(*secrets)


def redact(text: str) -> str:
    return _filter.redact(text)


def setup_logging(
    root_logger: str,
    api_logger: str,
    level: str = "INFO",
    secrets: Iterable[str] = (),
    trace_api: str = "off",
) -> None:
    """Configure the server's logger (and the shared `mcp_kit` one). Idempotent.

    The portal-call lines (and the per-tool call totals) go to `api_logger`. They are printed
    only when tracing is on: otherwise that logger only lets warnings through, whatever the
    general log level is.
    """
    _filter.add(*secrets)
    logging.getLogger(api_logger).setLevel(logging.INFO if trace_api != "off" else logging.WARNING)
    for name in (root_logger, KIT_LOGGER):
        logger = logging.getLogger(name)
        logger.setLevel(level)
        logger.propagate = False
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S"
            )
        )
        handler.addFilter(_filter)
        logger.addHandler(handler)
    # httpx logs every request at INFO; keep our own log readable and URL-free by default.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
