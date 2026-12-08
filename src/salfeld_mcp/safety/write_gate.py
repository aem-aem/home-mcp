"""Every write goes through here: preview first, apply only with confirm=true, then re-read.

The gate itself is shared with the other servers (see mcp_kit.write_gate).
"""

from mcp_kit.write_gate import PENDING_MESSAGE, Plan, WriteGate

__all__ = ["PENDING_MESSAGE", "Plan", "WriteGate"]
