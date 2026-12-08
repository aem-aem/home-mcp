"""One log line per call made to the Salfeld portal (see mcp_kit.trace).

Lines go to the `salfeld_mcp.portal.api` logger. Never written, in any mode: the password, the
e-mail address, the session id, and the body of any `login*` call.
"""

from __future__ import annotations

from mcp_kit.trace import DEFAULT_CHARS, DEFAULT_MODE, MODES
from mcp_kit.trace import ApiTrace as _KitApiTrace

from ..logging_setup import API_LOGGER

__all__ = ["DEFAULT_CHARS", "DEFAULT_MODE", "MODES", "ApiTrace"]


class ApiTrace(_KitApiTrace):
    def __init__(self, base_url: str, mode: str = DEFAULT_MODE, chars: int = DEFAULT_CHARS) -> None:
        super().__init__(
            base_url,
            mode,
            chars,
            logger_name=API_LOGGER,
            device_header="X-pcId",
            secret_path_prefixes=("login",),
        )
