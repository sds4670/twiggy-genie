"""LangGraph state for one Genie turn-loop, plus (de)serialization to the
`conversations.state_json` JSON blob. `token` and `tool_call_count` are per-turn only
and never persisted: a fresh short-lived MCP token is minted per request, and the
tool-call budget resets every turn."""
from typing import Annotated, TypedDict

from langchain_core.load import dumpd, load
from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    user_id: str
    conversation_id: str
    token: str
    awaiting_confirmation: bool
    last_confirmation_id: str | None
    confirmation_expires_at: str | None
    high_value_ack_needed: bool
    high_value_acked: bool
    tool_call_count: int
    last_llm_provider: str | None
    language: str | None


_PERSISTED_FLAGS = ("awaiting_confirmation", "last_confirmation_id", "confirmation_expires_at",
                    "high_value_ack_needed", "high_value_acked", "language")


def new_state(*, user_id: str, conversation_id: str, token: str) -> AgentState:
    return {
        "messages": [], "user_id": user_id, "conversation_id": conversation_id, "token": token,
        "awaiting_confirmation": False, "last_confirmation_id": None, "confirmation_expires_at": None,
        "high_value_ack_needed": False, "high_value_acked": False, "tool_call_count": 0,
        "last_llm_provider": None, "language": None,
    }


def load_state(blob: dict, *, user_id: str, conversation_id: str, token: str) -> AgentState:
    state = new_state(user_id=user_id, conversation_id=conversation_id, token=token)
    state["messages"] = [load(m, allowed_objects="messages") for m in (blob.get("messages") or [])]
    for k in _PERSISTED_FLAGS:
        if k in blob:
            state[k] = blob[k]
    return state


def dump_state(state: AgentState) -> dict:
    return {"messages": [dumpd(m) for m in state["messages"]],
           **{k: state.get(k) for k in _PERSISTED_FLAGS}}
