"""SSE chat endpoint over the LangGraph agent: streams tokens, tool-call start/end
events, and a final cart snapshot. State persists per user+conversation (`conversations`
table), so a page reload or a different device can resume the thread."""
import json

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..agent.graph import build_graph
from ..agent.state import dump_state, load_state
from ..core.db import SessionLocal, get_db
from ..core.security import make_token
from ..models import Conversation, User
from ..services.cart import view_cart
from .deps import current_user

router = APIRouter()


class ChatIn(BaseModel):
    message: str
    conversation_id: str | None = None


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _merge_state(full: dict, out: dict) -> None:
    """A node's streamed `output` carries only its delta (e.g. new messages, not the
    whole history) -- mirror add_messages' append semantics when folding it back in."""
    for k, v in out.items():
        full[k] = full.get("messages", []) + v if k == "messages" else v


@router.post("/chat")
async def chat(body: ChatIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    convo = db.get(Conversation, body.conversation_id) if body.conversation_id else None
    if not convo or convo.user_id != user.id:
        convo = Conversation(user_id=user.id)
        db.add(convo)
        db.commit()
    convo_id = convo.id

    # A fresh, short-lived token per turn: the model never sees it, only the MCP client does.
    token = make_token(user.id, 1)
    state = load_state(convo.state_json, user_id=user.id, conversation_id=convo_id, token=token)
    state["messages"].append(HumanMessage(content=body.message))
    graph = build_graph()

    async def gen():
        last_full_state = dict(state)
        tool_call_count = 0
        usage = {"input_tokens": 0, "output_tokens": 0}

        try:
            async for ev in graph.astream_events(state, version="v2"):
                kind, name, data = ev.get("event"), ev.get("name"), ev.get("data") or {}
                if kind == "on_chat_model_stream":
                    chunk = data.get("chunk")
                    text = getattr(chunk, "content", None)
                    if isinstance(text, str) and text:
                        yield _sse("token", {"text": text})
                elif kind == "on_chain_end" and name == "agent":
                    out = data.get("output") or {}
                    _merge_state(last_full_state, out)
                    for m in out.get("messages", []):
                        if isinstance(m, AIMessage):
                            for k, v in (m.usage_metadata or {}).items():
                                if k in usage:
                                    usage[k] += v
                            for tc in m.tool_calls:
                                tool_call_count += 1
                                yield _sse("tool_call_start", {"name": tc["name"], "args": tc.get("args") or {}})
                elif kind == "on_chain_end" and name == "tools":
                    out = data.get("output") or {}
                    _merge_state(last_full_state, out)
                    for m in out.get("messages", []):
                        if isinstance(m, ToolMessage):
                            content = m.content if isinstance(m.content, str) else json.dumps(m.content)
                            yield _sse("tool_call_end", {"result": content[:500]})
        except Exception as exc:  # the stream has already started (200 + headers sent);
            yield _sse("error", {"message": f"Genie hit an error: {exc}"})  # this is the only way to report it

        with SessionLocal() as db2:
            c = db2.get(Conversation, convo_id)
            c.state_json = dump_state(last_full_state)
            db2.commit()
            cart = view_cart(db2, db2.get(User, user.id))
        yield _sse("cart", cart)
        yield _sse("done", {"conversation_id": convo_id, "tool_call_count": tool_call_count, "usage": usage})

    return StreamingResponse(gen(), media_type="text/event-stream")
