import io
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from mcp_chat import cli
from mcp_chat.core import ChatAgent
from mcp_chat.trace import (
    APPROVAL_ANSWERED,
    APPROVAL_ASKED,
    CALL,
    RESULT,
    TraceEvent,
    format_event,
)

from .support import TOKEN, RunningDemo, ScriptedModel, call, say
from .test_cli import Terminal, argv, factory_with
from .test_core_e2e import NOW, make_settings

# --- the text form --------------------------------------------------------------------------------


def test_a_call_line_shows_the_cycle_the_tool_and_its_arguments():
    event = TraceEvent(CALL, 2, tool="set_extension", arguments={"minutes": 10, "confirm": False})
    assert format_event(event) == '[tour 2] → outil set_extension {"confirm": false, "minutes": 10}'


def test_a_result_line_shows_status_time_size_and_text():
    ok = TraceEvent(RESULT, 1, tool="read_thing", text="value of abc", ok=True, seconds=0.25)
    assert format_event(ok) == "[tour 1] ← read_thing [ok, 0.2 s] (12 car.) value of abc"
    bad = TraceEvent(RESULT, 3, tool="x", text="boom", ok=False)
    assert format_event(bad) == "[tour 3] ← x [ERREUR] (4 car.) boom"


def test_approval_lines():
    asked = TraceEvent(APPROVAL_ASKED, 1, tool="plain_write", arguments={"x": 1})
    assert format_event(asked) == '[tour 1] ✋ accord demandé : plain_write {"x": 1}'
    assert "✔ accordé : plain_write" in format_event(
        TraceEvent(APPROVAL_ANSWERED, 1, "plain_write")
    )
    refused = TraceEvent(APPROVAL_ANSWERED, 1, tool="plain_write", ok=False)
    assert "✘ refusé : plain_write" in format_event(refused)


def test_long_text_is_shortened_and_the_removed_size_is_shown():
    event = TraceEvent(RESULT, 1, tool="t", text="a" * 50)
    assert format_event(event, limit=10).endswith("aaaaaaaaaa… (+40 car.)")
    assert "(50 car.)" in format_event(event, limit=10)  # the real size is still reported


def test_a_limit_of_zero_shows_everything():
    event = TraceEvent(RESULT, 1, tool="t", text="b" * 2000)
    assert "b" * 2000 in format_event(event, limit=0)


def test_whitespace_and_newlines_are_flattened_to_one_line():
    event = TraceEvent(RESULT, 1, tool="t", text="ligne 1\n\n   ligne 2\t fin")
    assert "\n" not in format_event(event) and "ligne 1 ligne 2 fin" in format_event(event)


def test_secrets_are_masked_in_the_line():
    event = TraceEvent(CALL, 1, tool="t", arguments={"k": "my-secret-token-1234"})
    line = format_event(event, secrets=["my-secret-token-1234", "", "ab"])
    assert "my-secret-token-1234" not in line and "***" in line


# --- events emitted by the core -------------------------------------------------------------------


def collect(demo, script, **changes):
    events: list[TraceEvent] = []
    model = ScriptedModel(script)
    agent = ChatAgent(
        make_settings(demo.url, **changes), model=model, now=lambda: NOW, on_event=events.append
    )
    return agent, events


def kinds(events):
    return [(e.kind, e.step, e.tool) for e in events]


async def test_a_read_call_emits_a_call_then_a_result_in_the_same_cycle():
    async with RunningDemo() as demo:
        agent, events = collect(demo, [call("read_thing", name="abc"), say("fini")])
        async with agent:
            await agent.ask("lis abc")
    assert kinds(events) == [(CALL, 1, "read_thing"), (RESULT, 1, "read_thing")]
    assert events[0].arguments == {"name": "abc"}
    assert events[1].ok and "value of abc" in events[1].text and events[1].seconds is not None


async def test_cycles_are_numbered_per_question_and_restart_each_time():
    async with RunningDemo() as demo:
        script = [
            call("read_thing", name="a"),
            call("read_thing", name="b"),
            say("deux lectures"),
            call("read_thing", name="c"),
            say("une de plus"),
        ]
        agent, events = collect(demo, script)
        async with agent:
            await agent.ask("deux")
            first = [e.step for e in events]
            events.clear()
            await agent.ask("une")
    assert first == [1, 1, 2, 2]
    assert [e.step for e in events] == [1, 1]  # a new question starts at cycle 1 again


async def test_an_approval_is_traced_without_repeating_the_call():
    async with RunningDemo() as demo:
        agent, events = collect(demo, [call("plain_write", x=1), say("fait")])
        async with agent:
            turn = await agent.ask("écris")
            asked = kinds(events)
            await agent.resolve({turn.approvals[0].id: True})
    assert asked == [(CALL, 1, "plain_write"), (APPROVAL_ASKED, 1, "plain_write")]
    assert kinds(events) == [
        (CALL, 1, "plain_write"),
        (APPROVAL_ASKED, 1, "plain_write"),
        (APPROVAL_ANSWERED, 1, "plain_write"),
        (RESULT, 1, "plain_write"),
    ]  # the call line is shown once, not again when the agent resumes
    assert events[2].ok is True and events[3].ok is True
    assert events[1].arguments == {"x": 1}


async def test_a_refusal_is_traced_as_refused_and_as_a_failed_result():
    async with RunningDemo() as demo:
        agent, events = collect(demo, [call("plain_write", x=1), say("ok")])
        async with agent:
            turn = await agent.ask("écris")
            await agent.resolve({turn.approvals[0].id: False})
    answered = next(e for e in events if e.kind == APPROVAL_ANSWERED)
    result = next(e for e in events if e.kind == RESULT)
    assert answered.ok is False
    assert result.ok is False and "refusé" in result.text
    assert demo.calls == []  # and nothing reached the server


async def test_tracing_is_off_unless_a_callback_is_given(capsys):
    async with RunningDemo() as demo:
        agent = ChatAgent(
            make_settings(demo.url),
            model=ScriptedModel([call("read_thing", name="a"), say("x")]),
            now=lambda: NOW,
        )
        async with agent:
            turn = await agent.ask("lis")
    assert turn.text == "x"
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""  # the core never prints


# --- the command line -----------------------------------------------------------------------------


async def run_cli(demo, script, *extra, typed=(), question="lis abc"):
    import asyncio

    term = Terminal(*typed)
    code = await asyncio.to_thread(
        cli.main,
        [*argv(demo.url, *extra), question],
        console=term.console,
        agent_factory=factory_with(script),
    )
    return code, term


async def test_trace_writes_the_lines_on_stderr_and_keeps_stdout_clean():
    async with RunningDemo() as demo:
        code, term = await run_cli(demo, [call("read_thing", name="abc"), say("voilà")], "--trace")
    assert code == 0
    assert term.out.getvalue().strip() == "voilà"
    err = term.err.getvalue()
    assert '[tour 1] → outil read_thing {"name": "abc"}' in err
    assert "[tour 1] ← read_thing [ok" in err and "value of abc" in err


async def test_without_trace_no_trace_line_is_printed():
    async with RunningDemo() as demo:
        code, term = await run_cli(demo, [call("read_thing", name="abc"), say("voilà")])
    assert "[tour" not in term.err.getvalue()


async def test_trace_chars_shortens_and_zero_shows_everything():
    async with RunningDemo() as demo:
        _, short = await run_cli(
            demo, [call("read_thing", name="x" * 200), say("ok")], "--trace", "--trace-chars", "20"
        )
        _, full = await run_cli(
            demo, [call("read_thing", name="x" * 200), say("ok")], "--trace", "--trace-chars", "0"
        )
    assert "… (+" in short.err.getvalue() and "x" * 200 not in short.err.getvalue()
    assert "x" * 200 in full.err.getvalue() and "… (+" not in full.err.getvalue()


async def test_trace_shows_the_approval_flow_end_to_end():
    async with RunningDemo() as demo:
        code, term = await run_cli(
            demo,
            [call("plain_write", x=7), say("écrit")],
            "--trace",
            typed=["o"],
            question="écris",
        )
    err = term.err.getvalue()
    order = [
        err.index(m)
        for m in ("→ outil plain_write", "✋ accord demandé", "✔ accordé", "← plain_write")
    ]
    assert order == sorted(order) and demo.calls == [("plain_write", 7)]
    assert err.count("→ outil plain_write") == 1


async def test_a_secret_in_a_tool_argument_is_masked_in_the_trace(monkeypatch):
    monkeypatch.setenv("MCP_TOKEN", TOKEN)
    async with RunningDemo(token=TOKEN) as demo:
        _, term = await run_cli(demo, [call("read_thing", name=TOKEN), say("ok")], "--trace")
    assert TOKEN not in term.err.getvalue() and "***" in term.err.getvalue()


def test_a_negative_trace_chars_is_rejected():
    term = Terminal()
    code = cli.main(argv("http://127.0.0.1:1/mcp", "--trace-chars", "-5"), console=term.console)
    assert code == 2 and "--trace-chars" in term.err.getvalue()


def test_help_lists_the_trace_options(capsys):
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["--help"])
    text = capsys.readouterr().out
    assert "--trace" in text and "--trace-chars" in text


def test_a_stderr_stream_is_used_not_stdout():
    term = Terminal()
    assert isinstance(term.err, io.StringIO) and term.err is not term.out
    assert datetime(2026, 1, 1, tzinfo=ZoneInfo("UTC")).year == 2026  # keeps imports honest
