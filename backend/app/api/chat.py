"""SSE chat endpoint over the LangGraph agent: streams tokens, tool-call start/end
events, and a final cart snapshot. State persists per user+conversation (`conversations`
table), so a page reload or a different device can resume the thread."""
import asyncio
import json
import logging

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..agent.graph import build_graph
from ..agent.guard import is_strict_affirmation
from ..agent.language import resolve_language
from ..agent.llm import AllProvidersFailedError, classify_llm_error, provider_model_name, provider_status
from ..agent.state import dump_state, load_state
from ..core.db import SessionLocal, get_db
from ..core.security import make_token
from ..models import Conversation, User
from ..services.cart import view_cart
from .deps import current_user

router = APIRouter()
logger = logging.getLogger(__name__)


class ChatIn(BaseModel):
    message: str
    conversation_id: str | None = None
    # Explicit language picker from the frontend (voice/UI language selector),
    # one of "en"/"hi"/"hinglish". None lets resolve_language() auto-detect
    # from the message, or keep the conversation's previously resolved language.
    language: str | None = None


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _text_of(content) -> str:
    """Gemini's content comes back as a list of content-part dicts
    (e.g. [{"type": "text", "text": "..."}]), not a plain string; a bare
    isinstance(content, str) check silently drops every reply."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            p if isinstance(p, str) else p.get("text", "")
            for p in content if isinstance(p, str) or (isinstance(p, dict) and p.get("type") == "text"))
    return ""


def _merge_state(full: dict, out: dict) -> None:
    """A node's streamed `output` carries only its delta (e.g. new messages, not the
    whole history) -- mirror add_messages' append semantics when folding it back in."""
    for k, v in out.items():
        full[k] = full.get("messages", []) + v if k == "messages" else v


@router.get("/chat/provider_status")
async def chat_provider_status(_user: User = Depends(current_user)):
    """Authenticated-only reliability visibility for the UI/ops: which LLM
    providers are configured and whether they're currently in cooldown. Never
    returns a credential or raw provider error text."""
    return provider_status()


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
    # The high-value ack may only be granted here, once per genuinely new incoming
    # message -- never inside the agent's own same-request tool-call retry loop
    # (graph.py), or a single pre-total "yes" could satisfy both the preview
    # confirmation and the high-value ack before the user ever saw the total.
    if state["high_value_ack_needed"] and not state["high_value_acked"] and is_strict_affirmation(body.message):
        state["high_value_acked"] = True
    state["language"] = resolve_language(body.message, requested=body.language, previous=state.get("language"))
    state["messages"].append(HumanMessage(content=body.message))
    graph = build_graph()

    async def produce(queue: asyncio.Queue):
        """Runs as its own top-level task, not nested inside Starlette's
        StreamingResponse task group: the MCP client opens its own anyio task
        group per call, and nesting that inside the response generator's task
        raced with Starlette's disconnect-watcher task group and crashed every
        turn with an opaque "unhandled errors in a TaskGroup" (see T9 deploy
        notes). Decoupling onto an independent task fixed it."""
        last_full_state = dict(state)
        tool_call_count = 0
        usage = {"input_tokens": 0, "output_tokens": 0}
        streamed_text_this_turn = False
        any_text_sent = False

        try:
            async for ev in graph.astream_events(state, version="v2"):
                kind, name, data = ev.get("event"), ev.get("name"), ev.get("data") or {}
                if kind == "on_chat_model_stream":
                    chunk = data.get("chunk")
                    text = _text_of(getattr(chunk, "content", None))
                    if text:
                        streamed_text_this_turn = True
                        any_text_sent = True
                        await queue.put(_sse("token", {"text": text}))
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
                                await queue.put(_sse("tool_call_start",
                                                     {"name": tc["name"], "args": tc.get("args") or {}}))
                            if not m.tool_calls and not streamed_text_this_turn:
                                # Some replies never emit on_chat_model_stream deltas (a
                                # provider response whose chunks carried no text, e.g. after
                                # a tool-heavy turn) -- make sure the final reply still
                                # reaches the user instead of a silent, empty turn.
                                text = _text_of(m.content)
                                if text:
                                    any_text_sent = True
                                    await queue.put(_sse("token", {"text": text}))
                    streamed_text_this_turn = False
                elif kind == "on_chain_end" and name == "tools":
                    out = data.get("output") or {}
                    _merge_state(last_full_state, out)
                    for m in out.get("messages", []):
                        if isinstance(m, ToolMessage):
                            content = m.content if isinstance(m.content, str) else json.dumps(m.content)
                            # The frontend's ResultCards JSON.parse()s this to render structured
                            # dish/menu cards -- truncating it here (an earlier, debugging-trace-only
                            # "[:500]" cut) could sever it mid-object and silently break JSON.parse(),
                            # making real cards disappear with no error (section 2.1 of the Dec 2026
                            # audit). The full structured result travels over the wire; any length
                            # limiting for a *display* trace is a frontend-only concern (ToolCallTrace
                            # already renders its own collapsed summary, not this raw string).
                            await queue.put(_sse("tool_call_end", {"result": content}))
        except Exception as exc:  # the stream has already started (200 + headers sent);
            logger.exception("agent turn failed")  # this is the only way to report it to the client
            # A friendly reply, not just the raw error event, so the user (and the
            # eval harness, which only reads "token" events) never see a blank turn
            # when the LLM call fails outright (e.g. provider rate-limiting). Daily
            # quota exhaustion gets its own distinct, honest message (it will not
            # recover on retry within this process) instead of the generic fallback,
            # so a human reading the chat -- or the eval harness -- isn't misled into
            # thinking this was a passing or even a transient turn.
            if isinstance(exc, AllProvidersFailedError):
                # Every candidate in failover_candidates() failed this turn (e.g. Gemini's
                # daily quota is exhausted AND Groq is also down, or no GROQ_API_KEY is
                # configured so there was nothing to fail over to) -- one honest, combined
                # message, with each provider's own error logged for diagnosis.
                kind = "all_providers_failed"
                logger.error("all LLM providers failed this turn: %s",
                            {p: str(e) for p, e in exc.errors.items()})
                text = ("Genie's AI providers are all unavailable right now (tried: "
                        f"{', '.join(exc.errors)}). Please try again later.")
            else:
                kind = classify_llm_error(exc)
                if kind == "daily_quota":
                    text = ("Genie's AI provider has hit its daily request quota and won't be back "
                            "until the quota window resets. This isn't something retrying will fix "
                            "right now -- please try again later.")
                elif kind == "rate_limited":
                    text = "Genie's AI provider is briefly rate-limited. Please try again in a moment."
                else:
                    text = ("Sorry, I'm having trouble reaching the ordering assistant right now. "
                            "Please try again in a moment.")
            await queue.put(_sse("token", {"text": text}))
            await queue.put(_sse("error", {"message": f"Genie hit an error: {exc}", "kind": kind}))
            any_text_sent = True

        if not any_text_sent:
            # Belt-and-suspenders: the turn finished with no exception, but nothing
            # was ever said to the user (seen live: the last agent reply had neither
            # tool calls nor any real text -- a genuinely empty provider response).
            # Never let a turn end in total silence; a short, honest line beats a
            # blank reply the user (or the eval harness) can't distinguish from a
            # hang.
            await queue.put(_sse("token", {
                "text": "Sorry, I didn't get a clear answer back that time -- could you rephrase, "
                        "or try again?"}))

        with SessionLocal() as db2:
            c = db2.get(Conversation, convo_id)
            c.state_json = dump_state(last_full_state)
            db2.commit()
            cart = view_cart(db2, db2.get(User, user.id))
        await queue.put(_sse("cart", cart))
        used_provider = last_full_state.get("last_llm_provider")
        await queue.put(_sse("done", {
            "conversation_id": convo_id, "tool_call_count": tool_call_count, "usage": usage,
            # Which provider actually answered this turn (Gemini, or Groq on
            # failover) -- the eval harness records this per case so a before/after
            # comparison isn't silently mixing results from two different models.
            "llm_provider": used_provider,
            "llm_model": provider_model_name(used_provider) if used_provider else None,
            # The language this turn was resolved to ("en"/"hi"/"hinglish") -- lets the
            # UI pick a matching speech-synthesis voice/locale for voice replies.
            "language": last_full_state.get("language") or "en",
            # Lets the UI disable "confirm & place order" unless a preview is
            # actually outstanding and not yet expired -- the real gate is
            # still server-side (orders.py place_order), this is just so the
            # button doesn't invite a click that will silently no-op.
            "awaiting_confirmation": last_full_state.get("awaiting_confirmation", False),
            "confirmation_expires_at": last_full_state.get("confirmation_expires_at"),
            "high_value_ack_needed": last_full_state.get("high_value_ack_needed", False),
        }))
        await queue.put(None)

    async def gen():
        queue: asyncio.Queue = asyncio.Queue()
        task = asyncio.create_task(produce(queue))
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
        finally:
            await task

    return StreamingResponse(gen(), media_type="text/event-stream")
