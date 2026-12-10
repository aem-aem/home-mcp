"""The agent core against a real MCP server over real HTTP, with a scripted LLM."""

from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from mcp_chat.config import ChatSettings
from mcp_chat.core import ChatAgent, ChatError

from .support import TOKEN, RunningDemo, ScriptedModel, call, cut_off, free_port, say

PARIS = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 11, 28, 18, 30, tzinfo=PARIS)


def make_settings(url, **changes) -> ChatSettings:
    base = ChatSettings(
        mcp_url=url,
        llm_base_url="http://llm.test/v1",
        llm_model="test-model",
        llm_api_key="llm-key-not-used",
        timezone=PARIS,
    )
    return replace(base, **changes)


def agent_for(demo, script, **changes):
    model = ScriptedModel(script)
    settings = make_settings(demo.url, **changes)
    return ChatAgent(settings, model=model, now=lambda: NOW), model


async def test_read_tool_runs_without_any_approval():
    async with RunningDemo() as demo:
        agent, model = agent_for(demo, [call("read_thing", name="abc"), say("c'est fait")])
        async with agent:
            turn = await agent.ask("lis abc")
    assert turn.text == "c'est fait" and not turn.needs_approval
    assert demo.calls == [("read_thing", "abc")]


async def test_tools_are_discovered_over_http():
    async with RunningDemo() as demo:
        agent, _ = agent_for(demo, [])
        async with agent:
            assert agent.tool_names == ["plain_write", "read_thing", "unannotated", "write_thing"]


# --- policy "writes" (default) ------------------------------------------------------------------


async def test_writes_policy_asks_for_every_non_read_only_tool():
    async with RunningDemo() as demo:
        agent, _ = agent_for(demo, [call("plain_write", x=1)])
        async with agent:
            turn = await agent.ask("écris")
    assert turn.needs_approval and demo.calls == []  # nothing reached the server
    [approval] = turn.approvals
    assert (approval.tool, approval.arguments) == ("plain_write", {"x": 1})


async def test_writes_policy_treats_an_unannotated_tool_as_a_write():
    async with RunningDemo() as demo:
        agent, _ = agent_for(demo, [call("unannotated", x=2)])
        async with agent:
            turn = await agent.ask("go")
    assert turn.needs_approval and demo.calls == []


async def test_writes_policy_also_asks_for_a_preview():
    async with RunningDemo() as demo:
        agent, _ = agent_for(demo, [call("write_thing", value=3)])
        async with agent:
            turn = await agent.ask("go")
    assert turn.needs_approval and demo.calls == []


async def test_approving_runs_the_call_and_returns_the_final_answer():
    async with RunningDemo() as demo:
        agent, _ = agent_for(demo, [call("plain_write", x=1), say("terminé")])
        async with agent:
            turn = await agent.ask("écris")
            turn = await agent.resolve({turn.approvals[0].id: True})
    assert turn.text == "terminé" and demo.calls == [("plain_write", 1)]


async def test_refusing_never_reaches_the_server_and_the_model_is_told():
    async with RunningDemo() as demo:
        agent, model = agent_for(demo, [call("plain_write", x=1), say("d'accord, j'arrête")])
        async with agent:
            turn = await agent.ask("écris")
            turn = await agent.resolve({turn.approvals[0].id: False})
    assert turn.text == "d'accord, j'arrête"
    assert demo.calls == []
    assert model.seen[-1]["messages"] >= 3  # the refusal went back to the model as a tool result


async def test_an_approval_covers_one_call_only():
    async with RunningDemo() as demo:
        script = [call("plain_write", x=1), call("plain_write", x=2), say("fini")]
        agent, _ = agent_for(demo, script)
        async with agent:
            first = await agent.ask("deux écritures")
            second = await agent.resolve({first.approvals[0].id: True})
            assert second.needs_approval, "the second write must ask again"
            assert demo.calls == [("plain_write", 1)]
            done = await agent.resolve({second.approvals[0].id: True})
    assert done.text == "fini" and demo.calls == [("plain_write", 1), ("plain_write", 2)]


# --- policy "confirm-flag" ------------------------------------------------------------------------


async def test_confirm_flag_lets_a_preview_through_without_approval():
    async with RunningDemo() as demo:
        agent, _ = agent_for(
            demo, [call("write_thing", value=3), say("aperçu vu")], approval="confirm-flag"
        )
        async with agent:
            turn = await agent.ask("go")
    assert turn.text == "aperçu vu" and demo.calls == []  # a preview does not write


@pytest.mark.parametrize("flag", [True, "true", "True", 1])
async def test_confirm_flag_gates_a_confirmed_call_however_the_model_spells_true(flag):
    async with RunningDemo() as demo:
        agent, _ = agent_for(
            demo, [call("write_thing", value=3, confirm=flag)], approval="confirm-flag"
        )
        async with agent:
            turn = await agent.ask("go")
    assert turn.needs_approval and demo.calls == []


async def test_confirm_flag_confirmed_call_runs_after_approval():
    async with RunningDemo() as demo:
        agent, _ = agent_for(
            demo,
            [call("write_thing", value=3, confirm=True), say("ok")],
            approval="confirm-flag",
        )
        async with agent:
            turn = await agent.ask("go")
            turn = await agent.resolve({turn.approvals[0].id: True})
    assert turn.text == "ok" and demo.calls == [("write_thing", 3)]


async def test_confirm_flag_still_gates_a_write_that_cannot_preview():
    async with RunningDemo() as demo:
        agent, _ = agent_for(demo, [call("plain_write", x=9)], approval="confirm-flag")
        async with agent:
            turn = await agent.ask("go")
    assert turn.needs_approval and demo.calls == []


# --- policy "none" and read-only ------------------------------------------------------------------


async def test_policy_none_runs_everything_without_asking():
    async with RunningDemo() as demo:
        agent, _ = agent_for(demo, [call("plain_write", x=5), say("fait")], approval="none")
        async with agent:
            turn = await agent.ask("go")
    assert turn.text == "fait" and demo.calls == [("plain_write", 5)]


async def test_read_only_exposes_only_tools_declared_read_only():
    async with RunningDemo() as demo:
        agent, model = agent_for(demo, [say("salut")], read_only=True)
        async with agent:
            assert agent.tool_names == ["read_thing"]
            await agent.ask("bonjour")
    assert model.seen[0]["tools"] == ["read_thing"]


# --- connection and token -----------------------------------------------------------------------


async def test_the_token_is_sent_and_required():
    async with RunningDemo(token=TOKEN) as demo:
        good, _ = agent_for(demo, [say("ok")], mcp_token=TOKEN)
        async with good:
            assert "read_thing" in good.tool_names
        bad, _ = agent_for(demo, [], mcp_token="wrong-token-wrong-token")
        with pytest.raises(ChatError) as exc:
            await bad.start()
        assert "wrong-token" not in str(exc.value) and demo.url in str(exc.value)
        none, _ = agent_for(demo, [])
        with pytest.raises(ChatError):
            await none.start()


async def test_unreachable_server_fails_with_the_url_and_no_secret():
    url = f"http://127.0.0.1:{free_port()}/mcp"
    agent = ChatAgent(make_settings(url, mcp_token=TOKEN), model=ScriptedModel([]), now=lambda: NOW)
    with pytest.raises(ChatError) as exc:
        await agent.start()
    assert url in str(exc.value) and TOKEN not in str(exc.value)


# --- conversation state and prompt --------------------------------------------------------------


async def test_history_is_kept_then_reset_forgets_it():
    async with RunningDemo() as demo:
        agent, model = agent_for(demo, [say("un"), say("deux"), say("trois")])
        async with agent:
            await agent.ask("premier")
            await agent.ask("second")
            kept = model.seen[1]["messages"]
            agent.reset()
            await agent.ask("après reset")
    assert kept == 3 and model.seen[2]["messages"] == 1


async def test_the_system_prompt_has_its_placeholders_filled_in(tmp_path):
    prompt = tmp_path / "p.md"
    prompt.write_text("Rôle X. Nous sommes le {{weekday}} {{date}} à {{time}} ({{timezone}}).")
    async with RunningDemo() as demo:
        agent, model = agent_for(demo, [say("ok")], prompt_file=prompt)
        async with agent:
            await agent.ask("hello")
    sent = model.seen[0]["system_prompt"]
    assert sent == "Rôle X. Nous sommes le samedi 28/11/2026 à 18:30 (Europe/Paris)."


async def test_changing_the_prompt_starts_a_fresh_conversation(tmp_path):
    other = tmp_path / "other.md"
    other.write_text("Autre rôle.")
    async with RunningDemo() as demo:
        agent, model = agent_for(demo, [say("a"), say("b")])
        async with agent:
            await agent.ask("premier")
            agent.set_prompt(other)
            await agent.ask("second")
    assert model.seen[1]["system_prompt"] == "Autre rôle."
    assert model.seen[1]["messages"] == 1  # history was cleared


async def test_asking_while_an_approval_is_pending_is_refused():
    async with RunningDemo() as demo:
        agent, _ = agent_for(demo, [call("plain_write", x=1)])
        async with agent:
            await agent.ask("écris")
            with pytest.raises(ChatError, match="sont en attente"):
                await agent.ask("autre chose")


async def test_resolve_needs_an_answer_for_each_pending_approval():
    async with RunningDemo() as demo:
        agent, _ = agent_for(demo, [call("plain_write", x=1)])
        async with agent:
            await agent.ask("écris")
            with pytest.raises(ChatError, match="Il manque une réponse"):
                await agent.resolve({})
            with pytest.raises(ChatError, match="Aucune approbation"):
                agent.reset()
                await agent.resolve({})


async def test_asking_before_start_is_an_error():
    agent = ChatAgent(make_settings("http://127.0.0.1:1/mcp"), model=ScriptedModel([]))
    with pytest.raises(ChatError, match="pas démarré"):
        await agent.ask("hello")


# --- a reply cut short by the maximum length ------------------------------------------------------


async def test_a_reply_cut_off_by_max_tokens_says_what_to_change():
    async with RunningDemo() as demo:
        agent, _ = agent_for(
            demo,
            [call("read_thing", name="abc"), cut_off("Voici le détail des limi")],
            max_tokens=1500,
        )
        async with agent:
            with pytest.raises(ChatError) as exc:
                await agent.ask("résume")
    message = str(exc.value)
    assert "1500 tokens" in message and "--max-tokens 3000" in message
    assert "LLM_MAX_TOKENS=3000" in message
    assert "Échec de l'appel" not in message  # not the generic message
    assert demo.calls == [("read_thing", "abc")]  # the tool part had worked


async def test_the_conversation_goes_on_after_a_cut_off_reply():
    async with RunningDemo() as demo:
        agent, _ = agent_for(demo, [cut_off("Voici le déta"), say("Réponse courte.")])
        async with agent:
            with pytest.raises(ChatError):
                await agent.ask("résume tout")
            turn = await agent.ask("en une phrase")
    assert turn.text == "Réponse courte."
