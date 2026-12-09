import asyncio
import sys

import pytest

from home_mcp.cli import SERVERS, build_parser, build_services, main
from mcp_kit.launcher import Service, run_services

LISTEN = (
    "import socket, sys, time\n"
    "s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n"
    "s.bind(('127.0.0.1', {port})); s.listen()\n"
    "print('hello from {name}', flush=True)\n"
    "{after}\n"
    "time.sleep(60)\n"
)


def free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def service(name: str, after: str = "") -> Service:
    port = free_port()
    code = LISTEN.format(port=port, name=name, after=after)
    return Service(name, (sys.executable, "-c", code), port)


async def test_both_start_prefix_their_output_and_stop_together():
    lines: list[str] = []
    a, b = service("alpha"), service("beta")
    stop = asyncio.Event()
    task = asyncio.create_task(run_services([a, b], write=lines.append, stop=stop))
    for _ in range(100):
        if any("beta prêt" in line for line in lines):
            break
        await asyncio.sleep(0.1)
    stop.set()
    assert await asyncio.wait_for(task, 20) == 0
    assert "[alpha] hello from alpha" in lines and "[beta] hello from beta" in lines
    assert f"alpha prêt : {a.url}" in lines and f"beta prêt : {b.url}" in lines


async def test_when_one_dies_the_others_are_stopped_and_it_is_reported():
    lines: list[str] = []
    a = service("alpha")
    b = service("beta", after="time.sleep(1); sys.exit(3)")
    code = await asyncio.wait_for(run_services([a, b], write=lines.append), 30)
    assert code == 1 and any("beta s'est arrêté" in line for line in lines)


async def test_a_server_that_never_starts_is_reported_and_stops_everything():
    lines: list[str] = []
    ok = service("alpha")
    broken = Service(
        "broken", (sys.executable, "-c", "print('boom'); raise SystemExit(2)"), free_port()
    )
    code = await asyncio.wait_for(run_services([ok, broken], write=lines.append), 30)
    assert code == 1
    assert "[broken] boom" in lines and any("broken n'a pas démarré" in line for line in lines)


async def test_a_server_that_is_too_slow_times_out():
    lines: list[str] = []
    slow = Service("slow", (sys.executable, "-c", "import time; time.sleep(60)"), free_port())
    code = await asyncio.wait_for(run_services([slow], write=lines.append, ready_timeout=1), 30)
    assert code == 1 and any("slow n'a pas démarré" in line for line in lines)


# --- the home-mcp command ---------------------------------------------------------------------


def test_default_services_are_both_servers_on_loopback_http():
    ports = {"salfeld": 8000, "ariston": 8001}
    services = build_services(list(SERVERS), ports, [])
    assert [s.name for s in services] == ["salfeld", "ariston"]
    for s, name in zip(services, ("salfeld-mcp", "ariston-mcp"), strict=True):
        assert s.command[0].endswith(name)
        assert s.command[1:4] == ("--transport", "streamable-http", "--port")
        assert s.command[4] == str(s.port)
        assert "--host" not in s.command  # loopback by default: no token needed
    assert [s.port for s in services] == [8000, 8001]


def test_trace_flags_and_subset_are_forwarded():
    args = build_parser().parse_args(
        ["--only", "ariston", "--trace-bodies", "--ariston-port", "9001"]
    )
    assert args.only == ["ariston"] and args.trace_bodies and args.ariston_port == 9001
    [s] = build_services(["ariston"], {"salfeld": 8000, "ariston": 9001}, ["--trace-bodies"])
    assert s.command[-1] == "--trace-bodies" and s.port == 9001


@pytest.mark.parametrize(
    "argv",
    [
        ["--salfeld-port", "0"],
        ["--ariston-port", "70000"],
        ["--salfeld-port", "8005", "--ariston-port", "8005"],
    ],
)
def test_bad_ports_are_refused_before_anything_starts(argv, capsys):
    assert main(argv) == 2
    assert "home-mcp:" in capsys.readouterr().err


# --- foreground program (home-chat) ---------------------------------------------------------


def alive(port: int) -> bool:
    import socket

    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.3).close()
        return True
    except OSError:
        return False


async def test_the_foreground_exit_code_is_returned_and_services_are_stopped():
    from mcp_kit.launcher import run_with_foreground

    lines: list[str] = []
    a, b = service("alpha"), service("beta")
    code = await asyncio.wait_for(
        run_with_foreground(
            [a, b], [sys.executable, "-c", "raise SystemExit(3)"], write=lines.append
        ),
        30,
    )
    assert code == 3
    assert not alive(a.port) and not alive(b.port)
    assert "[alpha] hello from alpha" in lines  # their output still goes to `write`


async def test_services_run_in_their_own_session_so_ctrl_c_does_not_reach_them():
    from mcp_kit.launcher import run_with_foreground

    lines: list[str] = []
    a = service(
        "alpha", after="import os; print('own-group', os.getpgid(0) == os.getpid(), flush=True)"
    )
    await asyncio.wait_for(
        run_with_foreground([a], [sys.executable, "-c", "pass"], write=lines.append), 30
    )
    assert "[alpha] own-group True" in lines


async def test_a_service_dying_closes_the_foreground_program_and_the_others():
    from mcp_kit.launcher import run_with_foreground

    lines: list[str] = []
    a = service("alpha")
    b = service("beta", after="time.sleep(1); sys.exit(3)")
    code = await asyncio.wait_for(
        run_with_foreground(
            [a, b], [sys.executable, "-c", "import time; time.sleep(60)"], write=lines.append
        ),
        30,
    )
    assert code == 1
    assert any(line.endswith("fermeture de la conversation.") for line in lines)
    assert not alive(a.port)


async def test_a_service_that_never_starts_means_the_foreground_never_runs(tmp_path):
    from mcp_kit.launcher import run_with_foreground

    marker = tmp_path / "ran"
    lines: list[str] = []
    broken = Service("broken", (sys.executable, "-c", "raise SystemExit(2)"), free_port())
    code = await asyncio.wait_for(
        run_with_foreground(
            [broken],
            [sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"],
            write=lines.append,
        ),
        30,
    )
    assert code == 1 and not marker.exists()
    assert "broken n'a pas démarré." in lines
