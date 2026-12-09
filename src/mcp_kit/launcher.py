"""Start several local servers with one command and stop them all together.

Each server runs as its own process (its own session, secrets and audit log); this module only
starts them, prefixes their output lines with their name, waits until each one accepts
connections, and stops everyone when one of them dies or when the user presses Ctrl-C.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal
import sys
from collections.abc import Callable
from dataclasses import dataclass

LOOPBACK = "127.0.0.1"
READY_TIMEOUT = 60.0
STOP_TIMEOUT = 10.0


@dataclass(frozen=True)
class Service:
    name: str
    command: tuple[str, ...]
    port: int

    @property
    def url(self) -> str:
        return f"http://{LOOPBACK}:{self.port}/mcp"


async def _pump(name: str, stream: asyncio.StreamReader, write: Callable[[str], None]) -> None:
    while line := await stream.readline():
        write(f"[{name}] {line.decode(errors='replace').rstrip()}")


async def _accepts_connections(port: int) -> bool:
    try:
        _, writer = await asyncio.open_connection(LOOPBACK, port)
    except OSError:
        return False
    writer.close()
    with contextlib.suppress(OSError):
        await writer.wait_closed()
    return True


async def _wait_ready(
    service: Service, process: asyncio.subprocess.Process, timeout: float
) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if process.returncode is not None:
            return False
        if await _accepts_connections(service.port):
            return True
        await asyncio.sleep(0.2)
    return False


async def _stop(processes: list[asyncio.subprocess.Process]) -> None:
    for process in processes:
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.terminate()
    for process in processes:
        try:
            await asyncio.wait_for(process.wait(), STOP_TIMEOUT)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()


async def run_services(
    services: list[Service],
    *,
    write: Callable[[str], None] | None = None,
    ready_timeout: float = READY_TIMEOUT,
    stop: asyncio.Event | None = None,
) -> int:
    """Run the services until one exits or `stop` is set. Returns 0 when asked to stop, else 1."""
    say = write or (lambda text: print(text, file=sys.stderr, flush=True))
    stop = stop or asyncio.Event()
    processes: list[asyncio.subprocess.Process] = []
    pumps: list[asyncio.Task[None]] = []
    try:
        for service in services:
            process = await asyncio.create_subprocess_exec(
                *service.command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            processes.append(process)
            assert process.stdout is not None
            pumps.append(asyncio.create_task(_pump(service.name, process.stdout, say)))

        for service, process in zip(services, processes, strict=True):
            if not await _wait_ready(service, process, ready_timeout):
                say(
                    f"{service.name} n'a pas démarré (voir ses messages ci-dessus) : arrêt de tout."
                )
                return 1
        for service in services:
            say(f"{service.name} prêt : {service.url}")

        waiters = {
            asyncio.create_task(p.wait()): s for p, s in zip(processes, services, strict=True)
        }
        stopper = asyncio.create_task(stop.wait())
        done, _ = await asyncio.wait({*waiters, stopper}, return_when=asyncio.FIRST_COMPLETED)
        died = [waiters[t] for t in done if t in waiters]
        for task in (*waiters, stopper):
            task.cancel()
        if died:
            say(f"{died[0].name} s'est arrêté : arrêt de tout.")
            return 1
        return 0
    finally:
        await _stop(processes)
        for pump in pumps:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(pump, 2)


async def run_with_foreground(
    services: list[Service],
    foreground: list[str],
    *,
    write: Callable[[str], None],
    ready_timeout: float = READY_TIMEOUT,
    stop: asyncio.Event | None = None,
) -> int:
    """Run the services in the background and `foreground` (an interactive program) in front.

    The services start in their own session, so a Ctrl-C typed in the terminal reaches only the
    foreground program. Whatever ends it (exit, Ctrl-C, a crash), every service is stopped
    afterwards. If a service dies first, the foreground program is stopped too.
    Returns the foreground program's exit code, or 1 when a service failed.
    """
    stop = stop or asyncio.Event()
    processes: list[asyncio.subprocess.Process] = []
    pumps: list[asyncio.Task[None]] = []
    front: asyncio.subprocess.Process | None = None
    try:
        for service in services:
            process = await asyncio.create_subprocess_exec(
                *service.command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,
            )
            processes.append(process)
            assert process.stdout is not None
            pumps.append(asyncio.create_task(_pump(service.name, process.stdout, write)))
        for service, process in zip(services, processes, strict=True):
            if not await _wait_ready(service, process, ready_timeout):
                write(f"{service.name} n'a pas démarré.")
                return 1

        front = await asyncio.create_subprocess_exec(*foreground)  # inherits the terminal
        front_wait = asyncio.create_task(front.wait())
        waiters = {
            asyncio.create_task(p.wait()): s for p, s in zip(processes, services, strict=True)
        }
        stopper = asyncio.create_task(stop.wait())
        done, _ = await asyncio.wait(
            {front_wait, *waiters, stopper}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in (*waiters, stopper):
            task.cancel()
        if front_wait in done:
            return front.returncode or 0
        died = [waiters[t] for t in done if t in waiters]
        if died:
            write(f"{died[0].name} s'est arrêté : fermeture de la conversation.")
        await _stop([front])
        return 1 if died else 0
    finally:
        if front is not None:
            await _stop([front])
        await _stop(processes)
        for pump in pumps:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(pump, 2)


def run_foreground_blocking(
    services: list[Service], foreground: list[str], *, write: Callable[[str], None]
) -> int:
    """Blocking entry point. SIGINT is left to the foreground program; SIGTERM stops everything."""

    async def main() -> int:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        # A handler (not SIG_IGN): the foreground program must not inherit "ignore Ctrl-C".
        loop.add_signal_handler(signal.SIGINT, lambda: None)
        loop.add_signal_handler(signal.SIGTERM, stop.set)
        return await run_with_foreground(services, foreground, write=write, stop=stop)

    return asyncio.run(main())


def run_until_interrupted(services: list[Service]) -> int:
    """Blocking entry point: Ctrl-C or SIGTERM stops every service."""

    async def main() -> int:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        return await run_services(services, stop=stop)

    return asyncio.run(main())
