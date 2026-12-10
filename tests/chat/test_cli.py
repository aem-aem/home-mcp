import io
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from mcp_chat import cli
from mcp_chat.config import ChatSettings
from mcp_chat.core import ChatAgent

from .support import TOKEN, RunningDemo, ScriptedModel, call, free_port, say

PARIS = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 11, 28, 18, 30, tzinfo=PARIS)


class Terminal:
    """A scripted keyboard and captured screens."""

    def __init__(self, *typed):
        self.typed = list(typed)
        self.prompts = []
        self.out, self.err = io.StringIO(), io.StringIO()

    def read(self, prompt=""):
        self.prompts.append(prompt)
        if not self.typed:
            raise EOFError
        return self.typed.pop(0)

    @property
    def console(self):
        return cli.Console(read=self.read, out=self.out, err=self.err)


def factory_with(script, model_holder=None):
    def make(settings: ChatSettings) -> ChatAgent:
        model = ScriptedModel(script)
        if model_holder is not None:
            model_holder.append(model)
        return ChatAgent(settings, model=model, now=lambda: NOW)

    return make


def argv(url, *extra):
    return [
        "--mcp-url",
        url,
        "--base-url",
        "http://llm.test/v1",
        "--model",
        "m",
        "--env-file",
        "/nonexistent",
        *extra,
    ]


# --- single question ------------------------------------------------------------------------------


async def test_a_single_question_prints_the_answer_and_exits_zero():
    async with RunningDemo() as demo:
        term = Terminal()
        code = await __import__("asyncio").to_thread(
            cli.main,
            [*argv(demo.url), "lis abc"],
            console=term.console,
            agent_factory=factory_with([call("read_thing", name="abc"), say("voilà")]),
        )
    assert code == 0 and term.out.getvalue().strip() == "voilà"
    assert "Connecté" in term.err.getvalue() and demo.calls == [("read_thing", "abc")]


async def test_a_refused_approval_in_single_question_mode():
    async with RunningDemo() as demo:
        term = Terminal("n")
        code = await __import__("asyncio").to_thread(
            cli.main,
            [*argv(demo.url), "écris"],
            console=term.console,
            agent_factory=factory_with([call("plain_write", x=1), say("d'accord, annulé")]),
        )
    assert code == 0 and term.out.getvalue().strip() == "d'accord, annulé"
    assert demo.calls == []
    shown = term.err.getvalue()
    assert "plain_write" in shown and '"x": 1' in shown  # the user saw tool and arguments


async def test_approving_runs_the_action():
    async with RunningDemo() as demo:
        term = Terminal("o")
        code = await __import__("asyncio").to_thread(
            cli.main,
            [*argv(demo.url), "écris"],
            console=term.console,
            agent_factory=factory_with([call("plain_write", x=4), say("écrit")]),
        )
    assert code == 0 and demo.calls == [("plain_write", 4)]


@pytest.mark.parametrize("answer", ["", "x", "peut-être", "no", "n"])
async def test_anything_but_a_clear_yes_is_a_refusal(answer):
    async with RunningDemo() as demo:
        term = Terminal(answer)
        await __import__("asyncio").to_thread(
            cli.main,
            [*argv(demo.url), "écris"],
            console=term.console,
            agent_factory=factory_with([call("plain_write", x=1), say("ok")]),
        )
    assert demo.calls == []


async def test_no_answer_at_all_means_refused():
    async with RunningDemo() as demo:
        term = Terminal()  # stdin closed
        await __import__("asyncio").to_thread(
            cli.main,
            [*argv(demo.url), "écris"],
            console=term.console,
            agent_factory=factory_with([call("plain_write", x=1), say("ok")]),
        )
    assert demo.calls == [] and "refusé" in term.err.getvalue()


# --- conversation ---------------------------------------------------------------------------------


async def test_interactive_session_with_commands():
    async with RunningDemo() as demo:
        term = Terminal("bonjour", "/tools", "/reset", "/inconnu", "", "/quit")
        code = await __import__("asyncio").to_thread(
            cli.main,
            argv(demo.url),
            console=term.console,
            agent_factory=factory_with([say("salut !")]),
        )
    out, err = term.out.getvalue(), term.err.getvalue()
    assert code == 0
    assert "salut !" in out and "read_thing" in out
    assert "Conversation effacée" in err and "Commande inconnue : /inconnu" in err
    assert term.prompts[0] == "> "


async def test_prompt_command_shows_then_changes_the_system_prompt(tmp_path):
    other = tmp_path / "autre.md"
    other.write_text("Tu es un pirate.")
    holder = []
    async with RunningDemo() as demo:
        term = Terminal("/prompt", f"/prompt {other}", "/prompt /nonexistent.md", "yo", "/quit")
        await __import__("asyncio").to_thread(
            cli.main,
            argv(demo.url),
            console=term.console,
            agent_factory=factory_with([say("arr")], holder),
        )
    out, err = term.out.getvalue(), term.err.getvalue()
    assert "Nous sommes le samedi 28/11/2026" in out  # /prompt showed the rendered default
    assert "Prompt chargé" in err and "Impossible de lire" in err
    assert holder[0].seen[0]["system_prompt"] == "Tu es un pirate."


async def test_ctrl_d_ends_the_session_cleanly():
    async with RunningDemo() as demo:
        term = Terminal()
        code = await __import__("asyncio").to_thread(
            cli.main, argv(demo.url), console=term.console, agent_factory=factory_with([])
        )
    assert code == 0


# --- startup problems -----------------------------------------------------------------------------


def test_missing_configuration_exits_2_and_names_the_setting(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY")
    term = Terminal()
    code = cli.main(
        [
            "--mcp-url",
            "http://x/mcp",
            "--base-url",
            "http://l/v1",
            "--model",
            "m",
            "--env-file",
            "/none",
        ],
        console=term.console,
    )
    assert code == 2 and "LLM_API_KEY" in term.err.getvalue()


def test_an_unreachable_server_exits_2_with_the_url_and_no_secret(monkeypatch):
    url = f"http://127.0.0.1:{free_port()}/mcp"
    monkeypatch.setenv("MCP_TOKEN", TOKEN)
    term = Terminal()
    code = cli.main(argv(url), console=term.console, agent_factory=factory_with([]))
    err = term.err.getvalue()
    assert code == 2 and url in err
    assert TOKEN not in err and "llm-key-for-tests-123" not in err


def test_approval_none_prints_a_warning():
    term = Terminal()
    url = f"http://127.0.0.1:{free_port()}/mcp"
    cli.main(argv(url, "--approval", "none"), console=term.console, agent_factory=factory_with([]))
    assert "Approbation désactivée" in term.err.getvalue()


def test_the_api_key_is_not_a_command_line_option(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.build_parser().parse_args(["--api-key", "sk-xxx"])
    assert exc.value.code == 2
    assert "api-key" in capsys.readouterr().err  # argparse: unrecognised argument


def test_help_documents_the_options_and_the_key_rule(capsys):
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["--help"])
    text = capsys.readouterr().out
    for needle in (
        "--mcp-url",
        "--base-url",
        "--model",
        "--system-prompt-file",
        "--approval",
        "LLM_API_KEY",
    ):
        assert needle in text


def test_without_the_agent_extra_the_message_says_how_to_install_it(monkeypatch):
    import sys

    for name in [m for m in sys.modules if m.split(".")[0] in ("strands", "openai")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "strands", None)  # importing it now raises ImportError
    term = Terminal()
    code = cli.main(argv("http://127.0.0.1:1/mcp"), console=term.console)
    assert code == 2
    assert "uv sync" in term.err.getvalue()
    assert "Traceback" not in term.err.getvalue()


def test_importing_the_command_line_does_not_import_strands():
    import subprocess
    import sys

    code = "import sys, mcp_chat.cli; print('strands' in sys.modules, 'openai' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert out.stdout.split() == ["False", "False"], out.stderr


# --- Ctrl-C -----------------------------------------------------------------------------------


def test_ctrl_c_is_not_left_to_asyncios_deferred_handler(monkeypatch):
    """With asyncio's own handler the first Ctrl-C does nothing until input() returns."""
    import signal

    seen = {}
    original = signal.getsignal(signal.SIGINT)

    def fake_run(coro):
        coro.close()
        seen["handler"] = signal.getsignal(signal.SIGINT)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli.asyncio, "run", fake_run)
    term = Terminal()
    code = cli.main(
        argv("http://127.0.0.1:1/mcp"), console=term.console, agent_factory=factory_with([])
    )
    assert code == 130 and "Interrompu" in term.err.getvalue()
    assert seen["handler"] not in (signal.default_int_handler, signal.SIG_DFL, signal.SIG_IGN)
    with pytest.raises(KeyboardInterrupt):
        seen["handler"](signal.SIGINT, None)
    assert signal.getsignal(signal.SIGINT) is original  # restored afterwards


# --- Up arrow / line editing ------------------------------------------------------------------


def test_line_editing_loads_readline_so_input_gets_a_history():
    forget = cli.enable_line_editing()
    import sys

    assert forget is not None and "readline" in sys.modules


def test_line_editing_is_optional(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def refuse_readline(name, *args, **kwargs):
        if name == "readline":
            raise ImportError("no readline here")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", refuse_readline)
    assert cli.enable_line_editing() is None  # no history, but nothing breaks


def test_forget_last_removes_only_the_last_history_entry():
    import readline

    forget = cli.enable_line_editing()
    readline.clear_history()
    readline.add_history("quels sont les limites ?")
    readline.add_history("o")
    forget()
    assert readline.get_current_history_length() == 1
    assert readline.get_history_item(1) == "quels sont les limites ?"
    forget()
    forget()  # nothing left: no error
    assert readline.get_current_history_length() == 0


def test_an_approval_answer_is_kept_out_of_the_history():
    from mcp_chat.core import PendingApproval

    term = Terminal("o")
    console = term.console
    forgotten = []
    console.forget_last_answer = lambda: forgotten.append(True)
    approval = PendingApproval(id="1", tool="write_thing", arguments={"value": 3})
    assert console.confirm(approval) is True
    assert forgotten == [True]
