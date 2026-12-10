"""A demo MCP server that speaks on stdin/stdout, started as a subprocess by the tests.

    python -m tests.chat.stdio_demo [--other]

It prints its pid on stderr (where an MCP server writes its logs) after DEMO_STARTUP_DELAY seconds.
"""

import os
import sys
import time

from .support import build_demo_server, build_other_server


def main() -> None:
    time.sleep(float(os.environ.get("DEMO_STARTUP_DELAY", "0")))
    server = (build_other_server if "--other" in sys.argv else build_demo_server)([])
    print(f"demo stdio server started pid={os.getpid()}", file=sys.stderr, flush=True)
    server.run("stdio")


if __name__ == "__main__":
    main()
