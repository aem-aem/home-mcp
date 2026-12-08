"""needs_approval / is_read_only on their own, with plain stand-ins for MCP tools."""

from types import SimpleNamespace

import pytest

from mcp_chat.answers import is_yes
from mcp_chat.policy import is_read_only, needs_approval


def tool(read_only=None, props=None, style="snake"):
    annotations = None
    if read_only is not None or style == "empty":
        key = "read_only_hint" if style == "snake" else "readOnlyHint"
        annotations = SimpleNamespace(**({key: read_only} if read_only is not None else {}))
    return SimpleNamespace(
        mcp_tool=SimpleNamespace(annotations=annotations),
        tool_spec={"inputSchema": {"json": {"properties": props or {}}}},
    )


READ = tool(read_only=True)
WRITE = tool(read_only=False)
UNKNOWN = tool(read_only=None)
PREVIEWING = tool(read_only=False, props={"confirm": {"type": "boolean"}})
PREVIEWING_UNANNOTATED = tool(read_only=None, props={"confirm": {"type": "boolean"}})


@pytest.mark.parametrize(
    "t,expected",
    [(READ, True), (WRITE, False), (UNKNOWN, False), (tool(read_only=True, style="camel"), True)],
)
def test_only_an_explicit_read_only_hint_counts_as_read_only(t, expected):
    assert is_read_only(t) is expected


def test_read_only_is_also_read_from_a_plain_tool_spec():
    t = SimpleNamespace(tool_spec={"annotations": {"readOnlyHint": True}})
    assert is_read_only(t) is True
    assert (
        is_read_only(SimpleNamespace(tool_spec={"annotations": {"readOnlyHint": "yes"}})) is False
    )
    assert is_read_only(SimpleNamespace()) is False


@pytest.mark.parametrize("policy", ["writes", "confirm-flag", "none"])
def test_a_read_only_tool_never_needs_approval(policy):
    assert needs_approval(policy, READ, {"anything": 1, "confirm": True}) is False


@pytest.mark.parametrize("t", [WRITE, UNKNOWN, PREVIEWING])
def test_writes_policy_gates_every_non_read_only_tool(t):
    assert needs_approval("writes", t, {}) is True
    assert needs_approval("writes", t, {"confirm": False}) is True


def test_none_never_gates():
    assert needs_approval("none", WRITE, {"confirm": True}) is False


@pytest.mark.parametrize("value", [True, "true", "TRUE", " yes ", "1", 1, "on", "oui"])
def test_confirm_flag_gates_a_confirmed_call_in_any_spelling(value):
    assert needs_approval("confirm-flag", PREVIEWING, {"confirm": value}) is True


@pytest.mark.parametrize("value", [False, "false", "no", 0, None, "", "0", [], {}])
def test_confirm_flag_lets_an_unconfirmed_call_through(value):
    assert needs_approval("confirm-flag", PREVIEWING, {"confirm": value}) is False


def test_confirm_flag_lets_a_call_without_the_argument_through_when_the_tool_can_preview():
    assert needs_approval("confirm-flag", PREVIEWING, {"value": 3}) is False  # default is False


@pytest.mark.parametrize("t", [WRITE, UNKNOWN])
def test_confirm_flag_gates_a_write_tool_that_has_no_confirm_argument(t):
    assert needs_approval("confirm-flag", t, {}) is True


def test_an_unannotated_tool_with_a_confirm_argument_follows_the_flag():
    assert needs_approval("confirm-flag", PREVIEWING_UNANNOTATED, {"confirm": False}) is False
    assert needs_approval("confirm-flag", PREVIEWING_UNANNOTATED, {"confirm": True}) is True


def test_an_unknown_policy_is_an_error():
    with pytest.raises(ValueError):
        needs_approval("sometimes", WRITE, {})


@pytest.mark.parametrize("answer", ["y", "Y", "yes", "o", "O", "oui", " Oui ", "true", "1"])
def test_clear_yes_answers(answer):
    assert is_yes(answer) is True


@pytest.mark.parametrize(
    "answer", ["", " ", "n", "non", "no", "peut-être", "yess", None, 1, True, []]
)
def test_everything_else_is_a_refusal(answer):
    assert is_yes(answer) is False
