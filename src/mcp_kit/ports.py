"""Which port each MCP server gets when they are served over Streamable HTTP.

The tools that start servers do not choose ports: they ask this module. A server always tries the
same port (computed from its name, so a client configured once keeps working), moves on to the next
one if it is taken by another server or by any program on the machine, and stays inside one range.
"""

from __future__ import annotations

import socket
import zlib
from collections.abc import Callable, Iterable

FIRST_PORT = 8100
PORT_COUNT = 900  # 8100 to 8999
LOOPBACK = "127.0.0.1"


class NoFreePortError(RuntimeError):
    """Every port of the range is in use."""


def is_free(port: int) -> bool:
    """True when nothing listens on this port of the loopback interface."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((LOOPBACK, port))
        except OSError:
            return False
    return True


def preferred_port(name: str) -> int:
    """The port a server tries first: the same one every time, whatever else is installed."""
    return FIRST_PORT + zlib.crc32(name.encode("utf-8")) % PORT_COUNT


def allocate_ports(names: Iterable[str], free: Callable[[int], bool] = is_free) -> dict[str, int]:
    """One distinct, free port per server name. Names are served in alphabetical order, so the
    result does not depend on the order they are given in."""
    taken: set[int] = set()
    ports: dict[str, int] = {}
    for name in sorted(set(names)):
        start = preferred_port(name) - FIRST_PORT
        for step in range(PORT_COUNT):
            port = FIRST_PORT + (start + step) % PORT_COUNT
            if port not in taken and free(port):
                taken.add(port)
                ports[name] = port
                break
        else:
            raise NoFreePortError(
                f"Aucun port libre entre {FIRST_PORT} et {FIRST_PORT + PORT_COUNT - 1}"
            )
    return ports
