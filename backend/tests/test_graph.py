import asyncio
import json
from dataclasses import replace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.agent import graph as graph_mod
from app.agent.graph import agent_node, tools_node
from app.agent.llm import AllProvidersFailedError
from app.agent.state import new_state


class _FakeLLM:
    """Stands in for a real ChatGoogleGenerativeAI/ChatGroq instance: same
    bind_tools()/ainvoke() surface agent_node actually calls."""
    def __init__(self, provider: str, fail_message: str | None = None, hang_seconds: float = 0):
        self.provider = provider
        self.fail_message = fail_message
        self.hang_seconds = hang_seconds

    def bind_tools(self, tools):
        return self

    async def ainvoke(self, messages):
        if self.hang_seconds:
            await asyncio.sleep(self.hang_seconds)
        if self.fail_message is not None:
            raise RuntimeError(self.fail_message)
        return AIMessage(content=f"reply from {self.provider}")


async def _fake_list_tool_schemas(token):
    return []


def _state_with_one_message():
    state = new_state(user_id="u1", conversation_id="c1", token="t")
    state["messages"] = [HumanMessage(content="hi")]
    return state


def test_high_value_ack_not_granted_by_same_turn_retry():
    """A rejected place_order must not flip high_value_acked using the very same
    user message that triggered it -- that would let one pre-total "yes" satisfy
    both the preview confirmation and the high-value ack (see graph.py)."""
    state = new_state(user_id="u1", conversation_id="c1", token="t")
    state["awaiting_confirmation"] = True
    state["high_value_ack_needed"] = True
    state["high_value_acked"] = False
    state["messages"] = [
        HumanMessage(content="yes place it"),
        AIMessage(content="", tool_calls=[
            {"name": "place_order", "args": {"confirmation_id": "x"}, "id": "1"}]),
    ]

    out = asyncio.run(tools_node(state))

    assert out["high_value_acked"] is False
    result = json.loads(out["messages"][0].content)
    assert result["ok"] is False
    assert result["error"]["code"] == "HIGH_VALUE_NOT_ACKED"


# ------------------------------------------------------------ provider failover ----

def test_agent_node_fails_over_to_groq_on_provider_outage(monkeypatch):
    monkeypatch.setattr(graph_mod.mcp_client, "list_tool_schemas", _fake_list_tool_schemas)
    monkeypatch.setattr(graph_mod, "failover_candidates", lambda: ["gemini", "groq"])
    monkeypatch.setattr(graph_mod, "build_llm", lambda provider=None: _FakeLLM(
        provider, fail_message="503 the model is overloaded" if provider == "gemini" else None))

    out = asyncio.run(agent_node(_state_with_one_message()))

    assert out["last_llm_provider"] == "groq"
    assert out["messages"][0].content == "reply from groq"


def test_agent_node_does_not_failover_on_non_eligible_error(monkeypatch):
    """A malformed-request error (bad parameter, unsupported schema) would almost
    certainly fail identically on a second provider too -- it must raise
    immediately, never silently try the secondary provider for no real gain."""
    attempted: list[str] = []

    def fake_build_llm(provider=None):
        attempted.append(provider)
        return _FakeLLM(provider, fail_message="400 Invalid value for 'temperature'")

    monkeypatch.setattr(graph_mod.mcp_client, "list_tool_schemas", _fake_list_tool_schemas)
    monkeypatch.setattr(graph_mod, "failover_candidates", lambda: ["gemini", "groq"])
    monkeypatch.setattr(graph_mod, "build_llm", fake_build_llm)

    with pytest.raises(RuntimeError, match="400 Invalid value"):
        asyncio.run(agent_node(_state_with_one_message()))
    assert attempted == ["gemini"]


def test_agent_node_fails_over_to_groq_on_gemini_auth_error(monkeypatch):
    """The exact live production scenario (24 Dec): Gemini's own API key was
    invalid (401 UNAUTHENTICATED), and the agent gave up immediately instead of
    trying Groq -- even though Groq was configured with its own, unaffected
    credential. A bad key on one provider says nothing about whether an
    independently-credentialed second provider works."""
    from app.agent import llm as llm_mod
    llm_mod.clear_cooldown("gemini")
    monkeypatch.setattr(graph_mod.mcp_client, "list_tool_schemas", _fake_list_tool_schemas)
    monkeypatch.setattr(graph_mod, "failover_candidates", lambda: ["gemini", "groq"])
    monkeypatch.setattr(graph_mod, "build_llm", lambda provider=None: _FakeLLM(
        provider, fail_message="API key not valid. Please pass a valid API key." if provider == "gemini" else None))

    out = asyncio.run(agent_node(_state_with_one_message()))

    assert out["last_llm_provider"] == "groq"
    assert out["messages"][0].content == "reply from groq"
    llm_mod.clear_cooldown("gemini")


def test_agent_node_raises_all_providers_failed_when_both_eligible_errors(monkeypatch):
    monkeypatch.setattr(graph_mod.mcp_client, "list_tool_schemas", _fake_list_tool_schemas)
    monkeypatch.setattr(graph_mod, "failover_candidates", lambda: ["gemini", "groq"])
    monkeypatch.setattr(graph_mod, "build_llm", lambda provider=None: _FakeLLM(
        provider, fail_message="503 the model is overloaded"))

    with pytest.raises(AllProvidersFailedError) as exc_info:
        asyncio.run(agent_node(_state_with_one_message()))
    assert set(exc_info.value.errors) == {"gemini", "groq"}


def test_agent_node_no_failover_candidate_means_gemini_only(monkeypatch):
    """No GROQ_API_KEY configured -> failover_candidates() returns just ["gemini"];
    a Gemini outage must surface as AllProvidersFailedError, not silently hang."""
    monkeypatch.setattr(graph_mod.mcp_client, "list_tool_schemas", _fake_list_tool_schemas)
    monkeypatch.setattr(graph_mod, "failover_candidates", lambda: ["gemini"])
    monkeypatch.setattr(graph_mod, "build_llm", lambda provider=None: _FakeLLM(
        provider, fail_message="503 the model is overloaded"))

    with pytest.raises(AllProvidersFailedError) as exc_info:
        asyncio.run(agent_node(_state_with_one_message()))
    assert set(exc_info.value.errors) == {"gemini"}


def test_agent_node_times_out_and_fails_over(monkeypatch):
    """A provider that never responds must not hang the whole turn -- it's bounded
    by LLM_REQUEST_TIMEOUT_SECONDS and treated as failover-eligible."""
    from app.agent import llm as llm_mod
    monkeypatch.setattr(graph_mod, "settings", replace(graph_mod.settings, llm_request_timeout_seconds=0.05))
    monkeypatch.setattr(graph_mod.mcp_client, "list_tool_schemas", _fake_list_tool_schemas)
    monkeypatch.setattr(graph_mod, "failover_candidates", lambda: ["gemini", "groq"])
    monkeypatch.setattr(graph_mod, "build_llm", lambda provider=None: _FakeLLM(
        provider, hang_seconds=1 if provider == "gemini" else 0))
    llm_mod.clear_cooldown("gemini")
    llm_mod.clear_cooldown("groq")

    out = asyncio.run(agent_node(_state_with_one_message()))

    assert out["last_llm_provider"] == "groq"
    assert out["messages"][0].content == "reply from groq"
    llm_mod.clear_cooldown("gemini")


def test_agent_node_puts_failed_provider_in_cooldown(monkeypatch):
    """So the NEXT turn skips straight to the provider that's actually working,
    instead of wasting another full request + its own retries on Gemini first."""
    from app.agent import llm as llm_mod
    monkeypatch.setattr(graph_mod.mcp_client, "list_tool_schemas", _fake_list_tool_schemas)
    monkeypatch.setattr(graph_mod, "failover_candidates", llm_mod.failover_candidates)
    monkeypatch.setattr(graph_mod, "build_llm", lambda provider=None: _FakeLLM(
        provider, fail_message="429 requests per day limit exceeded" if provider == "gemini" else None))
    monkeypatch.setattr(llm_mod, "settings", replace(llm_mod.settings, llm_provider="gemini", groq_api_key="gsk_x"))
    llm_mod.clear_cooldown("gemini")
    llm_mod.clear_cooldown("groq")

    asyncio.run(agent_node(_state_with_one_message()))

    assert llm_mod.in_cooldown("gemini")
    assert llm_mod.failover_candidates() == ["groq"]
    llm_mod.clear_cooldown("gemini")


# -------------------------------------------------------- resilient tool calls ----
# Added after a live eval run surfaced a real bug: a transient MCP transport failure
# (reproduced locally as a genuine "database is locked" mid-commit, and live as an
# "SSE stream ended without a response") crashed the whole graph turn, leaving the
# user with nothing said at all. search_restaurants/get_menu/view_cart/track_order
# have no duplicate-mutation risk, so a transient failure on one of those gets one
# bounded retry; add_to_cart/preview_order/place_order/cancel_order never retry
# blindly (CLAUDE.md: never duplicate a transactional tool execution) and instead
# surface a normal tool-level error the agent can explain in its next turn.

async def _fake_call_tool_factory(fail_times: int, exc: Exception, ok_result: dict):
    calls = {"n": 0}

    async def _fake(token, name, args):
        calls["n"] += 1
        if calls["n"] <= fail_times:
            raise exc
        return ok_result

    return _fake, calls


def test_idempotent_tool_retries_once_on_transient_transport_error(monkeypatch):
    import httpx

    fake, calls = asyncio.run(_fake_call_tool_factory(
        fail_times=1, exc=httpx.ConnectError("boom"), ok_result={"ok": True, "data": {"results": []}}))
    monkeypatch.setattr(graph_mod.mcp_client, "call_tool", fake)
    state = new_state(user_id="u1", conversation_id="c1", token="t")
    state["messages"] = [
        HumanMessage(content="find food"),
        AIMessage(content="", tool_calls=[{"name": "search_restaurants", "args": {}, "id": "1"}]),
    ]

    out = asyncio.run(tools_node(state))

    assert calls["n"] == 2  # failed once, retried, succeeded
    result = json.loads(out["messages"][0].content)
    assert result == {"ok": True, "data": {"results": []}}


def test_idempotent_tool_gives_up_after_exhausting_its_one_retry(monkeypatch):
    import httpx

    fake, calls = asyncio.run(_fake_call_tool_factory(
        fail_times=99, exc=httpx.ConnectError("boom"), ok_result={"ok": True}))
    monkeypatch.setattr(graph_mod.mcp_client, "call_tool", fake)
    state = new_state(user_id="u1", conversation_id="c1", token="t")
    state["messages"] = [
        HumanMessage(content="find food"),
        AIMessage(content="", tool_calls=[{"name": "search_restaurants", "args": {}, "id": "1"}]),
    ]

    out = asyncio.run(tools_node(state))

    assert calls["n"] == 2  # exactly one retry, never an unbounded loop
    result = json.loads(out["messages"][0].content)
    assert result["ok"] is False
    assert result["error"]["code"] == "TOOL_UNAVAILABLE"


def test_add_to_cart_never_retried_on_transient_error(monkeypatch):
    """A mutating tool must fail fast on its only attempt -- retrying it after an
    ambiguous transport failure risks applying the same cart edit twice."""
    import httpx

    fake, calls = asyncio.run(_fake_call_tool_factory(
        fail_times=1, exc=httpx.ConnectError("boom"), ok_result={"ok": True, "data": {}}))
    monkeypatch.setattr(graph_mod.mcp_client, "call_tool", fake)
    state = new_state(user_id="u1", conversation_id="c1", token="t")
    state["messages"] = [
        HumanMessage(content="add it"),
        AIMessage(content="", tool_calls=[
            {"name": "add_to_cart", "args": {"dish_id": "D0001", "quantity": 1}, "id": "1"}]),
    ]

    out = asyncio.run(tools_node(state))

    assert calls["n"] == 1  # no retry at all for a mutating tool
    result = json.loads(out["messages"][0].content)
    assert result["ok"] is False
    assert result["error"]["code"] == "TOOL_UNAVAILABLE"
