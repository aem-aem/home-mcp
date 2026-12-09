from pathlib import Path

import pytest

from home_mcp import chat


def test_default_command_connects_to_both_servers_with_the_home_prompt():
    command = chat.build_chat_command({"salfeld": 8000, "ariston": 8001}, [])
    assert command[0].endswith("mcp-chat")
    urls = [command[i + 1] for i, a in enumerate(command) if a == "--mcp-url"]
    assert urls == [
        "http://127.0.0.1:8000/mcp,SALFELD_MCP_TOKEN",
        "http://127.0.0.1:8001/mcp,ARISTON_MCP_TOKEN",
    ]
    prompt = command[command.index("--system-prompt-file") + 1]
    assert Path(prompt).name == "maison.fr.md" and Path(prompt).is_file()
    assert command[command.index("--approval") + 1] == "confirm-flag"


def test_extra_arguments_are_forwarded_to_mcp_chat():
    command = chat.build_chat_command({"salfeld": 8000, "ariston": 8001}, ["--trace", "Bonjour ?"])
    assert command[-2:] == ["--trace", "Bonjour ?"]


@pytest.mark.parametrize(
    "extra,option",
    [
        (["--approval", "writes"], "--approval"),
        (["--approval=none"], "--approval"),
        (["--system-prompt-file", "x.md"], "--system-prompt-file"),
        (["--mcp-url", "http://z/mcp"], "--mcp-url"),
    ],
)
def test_an_option_given_by_the_user_replaces_the_default(extra, option):
    command = chat.build_chat_command({"salfeld": 8000, "ariston": 8001}, extra)
    given = [a for a in command if a == option or a.startswith(f"{option}=")]
    assert len(given) == 1


def test_known_options_are_not_forwarded():
    args, extra = chat.build_parser().parse_known_args(
        ["--ariston-port", "9001", "--show-server-logs", "--read-only", "salut"]
    )
    assert args.ariston_port == 9001 and args.show_server_logs
    assert extra == ["--read-only", "salut"]


@pytest.mark.parametrize(
    "argv", [["--salfeld-port", "0"], ["--salfeld-port", "8005", "--ariston-port", "8005"]]
)
def test_bad_ports_are_refused_before_anything_starts(argv, capsys):
    assert chat.main(argv) == 2
    assert "home-chat:" in capsys.readouterr().err


def test_the_agent_extra_is_required(monkeypatch, capsys):
    monkeypatch.setattr(chat.importlib.util, "find_spec", lambda name: None)
    assert chat.main([]) == 2
    assert "uv sync --extra agent" in capsys.readouterr().err
