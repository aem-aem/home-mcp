"""Append-only JSONL audit log of executed writes. Never contains secrets."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from .logging_setup import redact

log = logging.getLogger("mcp_kit.audit")

# Only these fields are ever written. Anything else is dropped, so a stray header or
# credential can not end up in the file by accident.
ALLOWED_FIELDS = (
    "ts",
    "tool",
    "device_id",
    "device_name",
    "args",
    "result",
    "error",
    "before",
    "after",
    "pending_sync",
)


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_clean(v) for v in value]
    if isinstance(value, bool | int | float) or value is None:
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    return redact(str(value))


class AuditLog:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock = asyncio.Lock()

    @property
    def path(self) -> Path:
        return self._path

    async def append(self, record: dict[str, Any]) -> None:
        """Write one line. Never raises: an audit failure must not hide a completed write."""
        entry = {k: _clean(record[k]) for k in ALLOWED_FIELDS if k in record}
        line = json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"
        async with self._lock:
            try:
                self._write(line)
            except OSError as exc:
                log.error("audit log write failed: %s", type(exc).__name__)

    def _write(self, line: str) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self._path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, line.encode("utf-8"))
        finally:
            os.close(fd)
