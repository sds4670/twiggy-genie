"""Regression test for the Dec 2026 audit's section 2.1 bug: chat.py used to
truncate a tool result to content[:500] before sending it over SSE, which can
sever a JSON object mid-string and silently break the frontend's
JSON.parse() -- making real structured dish cards disappear with no error.
Mocks the graph (no live LLM needed) so this runs in plain CI."""
import json

from langchain_core.messages import AIMessage, ToolMessage

from app.api import chat as chat_mod


class _FakeGraph:
    """Stands in for LangGraph's compiled graph: only astream_events is used
    by chat.py's produce(), so only that needs to exist here."""

    def __init__(self, events):
        self._events = events

    async def astream_events(self, state, version="v2"):
        for ev in self._events:
            yield ev


def test_tool_call_end_result_is_not_truncated(client, monkeypatch):
    token = client.post("/api/eval/token", json={"diet": "veg", "city": "Bengaluru"}).json()["token"]

    long_payload = {"ok": True, "data": {"restaurants": [{"name": "x" * 600, "dishes": []}]}}
    long_json = json.dumps(long_payload)
    assert len(long_json) > 500, "fixture must actually exceed the old 500-char cutoff"

    tool_msg = ToolMessage(content=long_json, tool_call_id="call_1")
    final_msg = AIMessage(content="Here are some options.")
    events = [
        {"event": "on_chain_end", "name": "tools", "data": {"output": {"messages": [tool_msg]}}},
        {"event": "on_chain_end", "name": "agent", "data": {"output": {"messages": [final_msg]}}},
    ]
    monkeypatch.setattr(chat_mod, "build_graph", lambda: _FakeGraph(events))

    with client.stream("POST", "/api/chat", json={"message": "hi"},
                       headers={"Authorization": f"Bearer {token}"}) as resp:
        body = "".join(resp.iter_text())

    assert "event: tool_call_end" in body
    chunk = body.split("event: tool_call_end\ndata: ", 1)[1].split("\n\n", 1)[0]
    result = json.loads(chunk)["result"]
    # Must round-trip exactly -- not cut off at the old 500-byte boundary --
    # and must still parse as JSON on its own, the way ResultCards.tsx does.
    assert result == long_json
    assert json.loads(result) == long_payload
