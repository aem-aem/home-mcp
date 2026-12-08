"""Log output for the command line. Light module: no Strands import.

Strands logs its own warnings through `logging`. Without a handler, Python prints them on stderr
in the middle of the conversation. One of them is harmless and repeats on every turn with a
reasoning model, so it is hidden by default; every other warning stays visible.
"""

from __future__ import annotations

import logging
import sys

# Notices that only say "this block of the history is not sent back to the model".
# Reasoning models return their thinking; the Chat Completions API can not take it back in
# a following turn, so it is dropped from the request. Nothing is lost or wrong.
HARMLESS_NOTICES = ("reasoningContent is not supported",)

_HANDLER_NAME = "mcp-chat-stderr"


class DropHarmlessNotices(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return not any(notice in message for notice in HARMLESS_NOTICES)


def configure_logging(verbose: bool = False) -> None:
    """Send Strands' logs to stderr. Idempotent. `verbose` shows everything at INFO and up."""
    logger = logging.getLogger("strands")
    for handler in list(logger.handlers):
        if handler.get_name() == _HANDLER_NAME:
            logger.removeHandler(handler)
    handler = logging.StreamHandler(sys.stderr)  # looked up now, so a redirected stderr is honoured
    handler.set_name(_HANDLER_NAME)
    handler.setFormatter(logging.Formatter("[%(levelname)s] %(name)s: %(message)s"))
    if not verbose:
        handler.addFilter(DropHarmlessNotices())
    logger.addHandler(handler)
    logger.setLevel(logging.INFO if verbose else logging.WARNING)
    logger.propagate = False  # we own the output: no duplicate through the root logger
