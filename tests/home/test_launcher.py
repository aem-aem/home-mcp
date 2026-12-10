import asyncio
import sys

from home_mcp.cli import build_services, main
from mcp_kit.discovery import discover
from mcp_kit.launcher import Service, run_services
from mcp_kit.ports import allocate_ports
from tests.server_packages import FakeServer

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


def fake_servers(install):
    install(
        FakeServer("alpha_mcp", doc="Alpha."),
        FakeServer("beta_mcp", doc="Beta."),
        FakeServer("gamma_mcp", doc="Gamma."),
    )


def test_the_services_are_the_discovered_servers_over_http_on_the_ports_mcp_kit_gives(install):
    fake_servers(install)
    servers = discover()
    ports = allocate_ports([s.name for s in servers])
    services = build_services(servers, ports, [])
    assert [s.name for s in services] == ["alpha_mcp", "beta_mcp", "gamma_mcp"]
    for service, server in zip(services, servers, strict=True):
        assert list(service.command[:3]) == server.command()
        assert service.command[3:6] == ("--transport", "streamable-http", "--port")
        assert service.command[6] == str(service.port) == str(ports[service.name])
        assert "--host" not in service.command  # loopback by default: no token needed


def test_trace_flags_are_forwarded_to_every_server(install):
    fake_servers(install)
    servers = discover()
    services = build_services(
        servers, allocate_ports([s.name for s in servers]), ["--trace-bodies"]
    )
    assert all(s.command[-1] == "--trace-bodies" for s in services)


def test_list_shows_the_servers_with_their_urls_and_starts_nothing(install, capsys):
    fake_servers(install)
    assert main(["--list"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in lines] == ["alpha_mcp", "beta_mcp", "gamma_mcp"]
    assert all("http://127.0.0.1:" in line and line.endswith("/mcp") for line in lines)


def test_only_starts_the_servers_asked_for_and_accepts_dashes(install, capsys):
    fake_servers(install)
    assert main(["--only", "beta-mcp", "--list"]) == 0
    assert [line.split()[0] for line in capsys.readouterr().out.splitlines()] == ["beta_mcp"]


def test_an_unknown_server_is_refused_with_the_list_of_the_installed_ones(install, capsys):
    fake_servers(install)
    assert main(["--only", "nope_mcp"]) == 2
    err = capsys.readouterr().err
    assert "nope_mcp" in err and "alpha_mcp" in err and "gamma_mcp" in err


def test_nothing_installed_is_reported(monkeypatch, capsys):
    from mcp_kit import discovery

    monkeypatch.setattr(discovery, "entry_points", lambda group: [])
    assert main([]) == 2
    assert "aucun serveur" in capsys.readouterr().err


def test_the_ports_of_a_server_do_not_depend_on_which_ones_are_started(install, capsys):
    fake_servers(install)
    main(["--list"])
    everything = dict(line.split() for line in capsys.readouterr().out.splitlines())
    main(["--only", "gamma_mcp", "--list"])
    alone = dict(line.split() for line in capsys.readouterr().out.splitlines())
    assert alone["gamma_mcp"] == everything["gamma_mcp"]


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
