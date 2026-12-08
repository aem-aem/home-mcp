"""Reading a human answer. Light module: no Strands import."""

from __future__ import annotations

from typing import Any

_YES = {"y", "yes", "o", "oui", "true", "1"}


def is_yes(response: Any) -> bool:
    """Only a clear yes counts. Empty, unknown or anything else is a refusal."""
    return isinstance(response, str) and response.strip().lower() in _YES
