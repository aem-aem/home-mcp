"""The command line of `home-chat`: the servers come from discovery, named after their package."""

import io
import shlex
import sys
from pathlib import Path

import pytest

import home_mcp.prompt as prompt_module
from home_mcp import chat
from mcp_kit.discovery import discover
from tests.server_packages import FakeServer

LOG = "/tmp/servers.log"


@pytest.fixture
def servers(install, tmp_path, monkeypatch):
    install(
        FakeServer(
            "tapo_like_mcp",
            doc="Plug.",
            prompt="# Plug\n\nintro\n\n## Use\n- {{tool:get_status}}\n",
        ),
        FakeServer(
            "heater_mcp",
            doc="Heater.",
            prompt="# Heater\n\nintro\n\n## Use\n- {{tool:get_status}}\n",
        ),
        FakeServer("kid_mcp", doc="Kid.", prompt="# Kid\n\nintro\n\n## Use\n- rule\n"),
    )
    monkeypatch.setattr(prompt_module, "GENERATED", str(tmp_path / "state" / "prompt.md"))
    return discover()


def option_values(argv, option):
    return [argv[i + 1] for i, a in enumerate(argv) if a == option]


def test_every_server_is_started_by_the_agent_under_its_package_name(servers):
    argv = chat.build_chat_argv([], log_target=LOG, servers=servers)
    commands = option_values(argv, "--mcp-command")
    assert [c.split("=", 1)[0] for c in commands] == ["heater_mcp", "kid_mcp", "tapo_like_mcp"]
    for command, server in zip(commands, servers, strict=True):
        assert shlex.split(command.split("=", 1)[1]) == [sys.executable, "-m", server.module]
    assert option_values(argv, "--approval") == ["confirm-flag"]
    assert option_values(argv, "--mcp-log") == [LOG]


def test_no_port_no_url_no_token_is_involved(servers):
    argv = chat.build_chat_argv([], log_target=LOG, servers=servers)
    assert "--mcp-url" not in argv and "--mcp-token-env" not in argv
    assert not any("127.0.0.1" in a or "http" in a for a in argv)


def test_the_prompt_is_assembled_for_the_servers_started(servers, tmp_path):
    argv = chat.build_chat_argv([], log_target=LOG, servers=servers[:2])
    text = Path(option_values(argv, "--system-prompt-file")[0]).read_text("utf-8")
    assert "heater_mcp" in text and "kid_mcp" in text and "tapo_like_mcp" not in text
    assert (tmp_path / "state" / "prompt.md").stat().st_mode & 0o777 == 0o600


def test_a_path_with_a_space_survives(servers, monkeypatch):
    monkeypatch.setattr(sys, "executable", "/opt/my tools/python")
    commands = option_values(
        chat.build_chat_argv([], log_target=LOG, servers=servers), "--mcp-command"
    )
    assert shlex.split(commands[0].split("=", 1)[1])[0] == "/opt/my tools/python"


def test_extra_arguments_are_forwarded_to_mcp_chat(servers):
    argv = chat.build_chat_argv(["--trace", "Bonjour ?"], log_target=LOG, servers=servers)
    assert argv[-2:] == ["--trace", "Bonjour ?"]


@pytest.mark.parametrize(
    "extra,option",
    [
        (["--approval", "writes"], "--approval"),
        (["--approval=none"], "--approval"),
        (["--system-prompt-file", "x.md"], "--system-prompt-file"),
        (["--mcp-log", "/tmp/x"], "--mcp-log"),
    ],
)
def test_an_option_given_by_the_user_replaces_the_default(servers, extra, option):
    argv = chat.build_chat_argv(extra, log_target=LOG, servers=servers)
    assert len([a for a in argv if a == option or a.startswith(f"{option}=")]) == 1


@pytest.mark.parametrize("option", [["--mcp-url", "http://z/mcp"], ["--mcp-command", "mine-mcp"]])
def test_choosing_your_own_servers_removes_the_discovered_ones(servers, option):
    argv = chat.build_chat_argv(option, log_target=LOG, servers=servers)
    assert not any("_mcp=" in a for a in argv)
    assert option_values(argv, "--mcp-command") in ([], ["mine-mcp"])


def test_the_options_of_home_chat_are_not_forwarded():
    parser = chat.build_parser()
    chat._add_options(parser)
    args, extra = parser.parse_known_args(["--show-server-logs", "--read-only", "salut"])
    assert args.show_server_logs and extra == ["--read-only", "salut"]
    assert parser.parse_known_args([])[0].server_log == chat.DEFAULT_LOG


def test_the_agent_dependencies_are_required(monkeypatch, capsys):
    monkeypatch.setattr(chat.importlib.util, "find_spec", lambda name: None)
    assert chat.main([]) == 2
    assert "uv sync" in capsys.readouterr().err


def test_nothing_installed_is_reported(monkeypatch, capsys):
    from mcp_kit import discovery

    monkeypatch.setattr(discovery, "entry_points", lambda group: [])
    assert chat.main(["--servers", "*"]) == 2
    assert "Aucun serveur MCP installé" in capsys.readouterr().err


def test_the_log_is_shown_after_a_startup_failure(monkeypatch, tmp_path, capsys, servers):
    log = tmp_path / "servers.log"
    log.write_text("starting x\nx-mcp: Variable X_USER manquante\n")
    import mcp_chat.cli as agent_cli

    monkeypatch.setattr(agent_cli, "main", lambda argv: 2)
    assert chat.main(["--servers", "*", "--server-log", str(log)]) == 2
    err = capsys.readouterr().err
    assert "X_USER manquante" in err and str(log) in err


def test_a_successful_run_prints_nothing_about_the_servers(monkeypatch, tmp_path, capsys, servers):
    log = tmp_path / "servers.log"
    log.write_text("noise\n")
    import mcp_chat.cli as agent_cli

    seen = {}
    monkeypatch.setattr(agent_cli, "main", lambda argv: seen.setdefault("argv", argv) and 0)
    assert chat.main(["--servers", "*", "--server-log", str(log), "Bonjour"]) == 0
    assert "noise" not in capsys.readouterr().err
    assert seen["argv"][-1] == "Bonjour" and option_values(seen["argv"], "--mcp-log") == [str(log)]


def test_show_server_logs_sends_the_servers_to_this_terminal(monkeypatch, servers):
    import mcp_chat.cli as agent_cli

    seen = {}
    monkeypatch.setattr(agent_cli, "main", lambda argv: seen.setdefault("argv", argv) and 0)
    chat.main(["--servers", "*", "--show-server-logs"])
    assert option_values(seen["argv"], "--mcp-log") == ["-"]


# --- choosing the servers ----------------------------------------------------------------------


def ask(servers, *answers):
    typed = list(answers)
    shown: list[str] = []

    def read(prompt):
        shown.append(prompt)
        if not typed:
            raise EOFError
        return typed.pop(0)

    return chat.ask_servers(servers, read, shown.append), shown


@pytest.mark.parametrize(
    "text,expected",
    [
        ("1", ["heater_mcp"]),
        ("2", ["kid_mcp"]),
        ("3", ["tapo_like_mcp"]),
        ("*", ["heater_mcp", "kid_mcp", "tapo_like_mcp"]),
        ("tous", ["heater_mcp", "kid_mcp", "tapo_like_mcp"]),
        ("1 3", ["heater_mcp", "tapo_like_mcp"]),
        ("3,1", ["heater_mcp", "tapo_like_mcp"]),  # menu order, whatever the order typed
        ("2 2", ["kid_mcp"]),
        ("kid_mcp", ["kid_mcp"]),
        ("kid-mcp", ["kid_mcp"]),
        ("Heater_MCP 3", ["heater_mcp", "tapo_like_mcp"]),
        ("1 *", ["heater_mcp", "kid_mcp", "tapo_like_mcp"]),
    ],
)
def test_what_can_be_typed(servers, text, expected):
    assert [s.name for s in chat.parse_selection(text, servers)] == expected


@pytest.mark.parametrize("text", ["", "   ", "0", "4", "99", "-1", "garage", "1 9", "1;3"])
def test_what_is_refused(servers, text):
    with pytest.raises(chat.SelectionError):
        chat.parse_selection(text, servers)


def test_a_wrong_number_gives_the_range_and_a_wrong_name_the_installed_packages(servers):
    with pytest.raises(chat.SelectionError, match="de 1 à 3"):
        chat.parse_selection("7", servers)
    with pytest.raises(chat.SelectionError) as exc:
        chat.parse_selection("garage", servers)
    assert "kid_mcp" in str(exc.value) and "heater_mcp" in str(exc.value)


def test_the_menu_lists_the_packages_numbered_from_one_with_their_title(servers):
    picked, shown = ask(servers, "2")
    assert [s.name for s in picked] == ["kid_mcp"]
    menu = [line for line in shown if line.startswith("  ")]
    assert [line.split(".")[0].strip() for line in menu] == ["1", "2", "3"]
    for line, server in zip(menu, servers, strict=True):
        assert server.name in line and server.title() in line


def test_the_question_says_how_to_choose_all(servers):
    _, shown = ask(servers, "*")
    assert any("*" in prompt and "tous" in prompt for prompt in shown)


def test_a_wrong_answer_asks_again_and_says_why(servers):
    picked, shown = ask(servers, "9", "garage", "1 3")
    assert [s.name for s in picked] == ["heater_mcp", "tapo_like_mcp"]
    assert any("Numéro inconnu" in line for line in shown)
    assert any("Serveur inconnu" in line for line in shown)


def test_closing_the_input_cancels(servers):
    with pytest.raises(EOFError):
        ask(servers, "9")


class _Tty(io.StringIO):
    def isatty(self):
        return True


def run(monkeypatch, argv, *, tty, typed=()):
    import mcp_chat.cli as agent_cli

    seen = {}
    monkeypatch.setattr(agent_cli, "main", lambda a: seen.setdefault("argv", a) and 0)
    monkeypatch.setattr(chat.sys, "stdin", _Tty() if tty else io.StringIO(""))
    answers = list(typed)
    monkeypatch.setattr("builtins.input", lambda prompt="": answers.pop(0))
    return chat.main(argv), seen.get("argv", [])


def started(argv):
    return [c.split("=", 1)[0] for c in option_values(argv, "--mcp-command")]


def test_at_a_terminal_the_user_is_asked(monkeypatch, servers):
    code, argv = run(monkeypatch, [], tty=True, typed=["1 3"])
    assert code == 0 and started(argv) == ["heater_mcp", "tapo_like_mcp"]


def test_star_at_the_terminal_starts_everything(monkeypatch, servers):
    _, argv = run(monkeypatch, [], tty=True, typed=["*"])
    assert len(started(argv)) == 3


def test_without_a_terminal_everything_starts_and_nothing_is_asked(monkeypatch, servers):
    code, argv = run(monkeypatch, [], tty=False)
    assert code == 0 and len(started(argv)) == 3


def test_the_servers_option_answers_in_advance(monkeypatch, servers):
    _, argv = run(monkeypatch, ["--servers", "kid_mcp"], tty=True)  # no input() call: no typed
    assert started(argv) == ["kid_mcp"]


def test_a_bad_servers_option_is_refused_before_anything_starts(monkeypatch, capsys, servers):
    code, argv = run(monkeypatch, ["--servers", "9"], tty=False)
    assert code == 2 and argv == [] and "home-chat:" in capsys.readouterr().err


def test_the_menu_is_skipped_when_the_user_brings_their_own_servers(monkeypatch, servers):
    _, argv = run(monkeypatch, ["--mcp-command", "mine-mcp"], tty=True)  # input() would fail
    assert option_values(argv, "--mcp-command") == ["mine-mcp"]


def test_closing_the_input_at_the_menu_ends_with_an_error(monkeypatch, capsys, servers):
    import mcp_chat.cli as agent_cli

    monkeypatch.setattr(agent_cli, "main", lambda a: 0)
    monkeypatch.setattr(chat.sys, "stdin", _Tty())

    def closed(prompt=""):
        raise EOFError

    monkeypatch.setattr("builtins.input", closed)
    assert chat.main([]) == 2
    assert "Aucun serveur choisi" in capsys.readouterr().err
