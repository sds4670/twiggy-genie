import asyncio
import json

from langchain_core.messages import AIMessage, HumanMessage

from app.agent.graph import tools_node
from app.agent.state import new_state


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
