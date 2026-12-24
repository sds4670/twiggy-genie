"""Thin REST wrapper over services/orders.py, for the frontend's order-tracking panel.
The agent talks to the same logic via MCP; this is just a convenience for plain HTTP."""
import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..core.db import SessionLocal, get_db
from ..core.errors import ServiceError
from ..models import User
from ..services.orders import (
    cancel_order,
    list_orders,
    place_order,
    preferences,
    preview_order,
    reorder,
    track_order,
)
from .deps import current_user

router = APIRouter()


@router.post("/orders/preview")
def preview(u: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        return preview_order(db, u)
    except ServiceError as e:
        raise HTTPException(409, e.message)


@router.post("/orders/confirm")
def confirm(
    confirmation_id: str,
    acknowledge_high_value: bool = False,
    u: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    try:
        return place_order(db, u, confirmation_id, acknowledge_high_value=acknowledge_high_value)
    except ServiceError as e:
        raise HTTPException(409, e.message)

_TERMINAL_STATUSES = {"DELIVERED", "CANCELLED"}
_STREAM_POLL_SECONDS = 2
_STREAM_MAX_TICKS = 300  # ~10 min at 2s/tick, then the client just reconnects


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.get("/orders/track")
def track(order_id: str | None = None, u: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        return track_order(db, u, order_id)
    except ServiceError as e:
        raise HTTPException(404, e.message)


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: str, u: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        return cancel_order(db, u, order_id)
    except ServiceError as e:
        raise HTTPException(409, e.message)


@router.get("/orders")
def list_(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return list_orders(db, u)


@router.get("/preferences")
def prefs(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return preferences(db, u)


@router.post("/orders/{order_id}/reorder")
def reorder_(order_id: str, u: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        return reorder(db, u, order_id)
    except ServiceError as e:
        raise HTTPException(404, e.message)


@router.get("/orders/stream")
async def stream(order_id: str | None = None, u: User = Depends(current_user)):
    """Genuine server-push status updates for ChatScreen's inline order-status
    message: a real long-lived SSE connection (same family as /api/chat's),
    not frontend polling. Internally it re-asks the authoritative source --
    track_order(), which reads the real Order row the simulator (see
    simulator/engine.py) is the only thing that ever advances -- on a short
    interval and only emits an event when the status actually changed, so it
    stays "push-shaped" to the client even though the server side is a poll
    loop over the one source of truth. Uses its own short-lived SessionLocal()
    per tick rather than the request-scoped dependency, so it isn't holding one
    DB transaction open for the whole stream (see chat.py's own produce() for
    the same discipline)."""
    user_id = u.id

    async def gen():
        last_status = None
        for _ in range(_STREAM_MAX_TICKS):
            with SessionLocal() as db2:
                user = db2.get(User, user_id)
                try:
                    status = track_order(db2, user, order_id)
                except ServiceError as e:
                    yield _sse("error", {"code": e.code, "message": e.message})
                    return
            if status["status"] != last_status:
                last_status = status["status"]
                yield _sse("status", status)
            if status["status"] in _TERMINAL_STATUSES:
                yield _sse("done", {})
                return
            await asyncio.sleep(_STREAM_POLL_SECONDS)
        yield _sse("done", {"reason": "stream_timeout"})

    return StreamingResponse(gen(), media_type="text/event-stream")
