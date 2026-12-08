import logging

import pytest

from mcp_chat import cli
from mcp_chat.logs import configure_logging

REASONING = (
    "reasoningContent is not supported in multi-turn conversations with the Chat Completions API"
)


@pytest.fixture
def screen(capsys):
    """Configure, log through Strands' own logger names, and return what reached each stream."""

    def emit(verbose, *records):
        configure_logging(verbose)
        for name, level, message in records:
            logging.getLogger(name).log(level, message)
        captured = capsys.readouterr()
        return captured.out, captured.err

    yield emit
    logging.getLogger("strands").handlers.clear()
    logging.getLogger("strands").propagate = True


def test_the_reasoning_notice_is_hidden_by_default(screen):
    out, err = screen(False, ("strands.models.openai", logging.WARNING, f"count=<1> | {REASONING}"))
    assert out == "" and err == ""


def test_the_notice_is_hidden_on_every_turn_not_only_the_first(screen):
    records = [
        ("strands.models.openai", logging.WARNING, f"count=<{n}> | {REASONING}") for n in (1, 2, 3)
    ]
    assert screen(False, *records) == ("", "")


def test_other_strands_warnings_stay_visible_and_go_to_stderr(screen):
    out, err = screen(
        False,
        ("strands.models.openai", logging.WARNING, f"count=<1> | {REASONING}"),
        ("strands.tools.registry", logging.WARNING, "tool_name=<x> | something real went wrong"),
    )
    assert out == "", "log lines must never be mixed into the answer on stdout"
    assert "something real went wrong" in err and "reasoningContent" not in err


def test_errors_are_never_hidden(screen):
    _, err = screen(False, ("strands.event_loop", logging.ERROR, "boom"))
    assert "[ERROR]" in err and "boom" in err


def test_info_and_debug_are_quiet_by_default(screen):
    assert screen(False, ("strands.agent", logging.INFO, "chatty")) == ("", "")


def test_verbose_shows_the_notice_and_info(screen):
    out, err = screen(
        True,
        ("strands.models.openai", logging.WARNING, f"count=<1> | {REASONING}"),
        ("strands.agent", logging.INFO, "a detail"),
    )
    assert out == "" and "reasoningContent is not supported" in err and "a detail" in err


def test_configuring_twice_does_not_print_twice(screen):
    configure_logging(False)
    out, err = screen(True, ("strands.agent", logging.WARNING, "once"))
    assert err.count("once") == 1


def test_the_notice_does_not_leak_through_the_root_logger(screen):
    root = logging.getLogger()
    seen = []

    class Collector(logging.Handler):
        def emit(self, record):
            seen.append(record.getMessage())

    collector = Collector()
    root.addHandler(collector)
    try:
        screen(False, ("strands.models.openai", logging.WARNING, f"count=<1> | {REASONING}"))
    finally:
        root.removeHandler(collector)
    assert seen == []


def test_the_command_line_has_a_verbose_option():
    assert cli.build_parser().parse_args(["--verbose"]).verbose is True
    assert cli.build_parser().parse_args(["-v"]).verbose is True
    assert cli.build_parser().parse_args([]).verbose is False
