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
    """A config/auth error (bad API key) can't be fixed by switching providers --
    it must raise immediately, never silently try the secondary provider."""
    attempted: list[str] = []

    def fake_build_llm(provider=None):
        attempted.append(provider)
        return _FakeLLM(provider, fail_message="401 API key not valid")

    monkeypatch.setattr(graph_mod.mcp_client, "list_tool_schemas", _fake_list_tool_schemas)
    monkeypatch.setattr(graph_mod, "failover_candidates", lambda: ["gemini", "groq"])
    monkeypatch.setattr(graph_mod, "build_llm", fake_build_llm)

    with pytest.raises(RuntimeError, match="401 API key not valid"):
        asyncio.run(agent_node(_state_with_one_message()))
    assert attempted == ["gemini"]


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
