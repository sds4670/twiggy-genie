"""Advances orders PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
on a timer (`Order.next_transition_at`). Real seconds = simulated minutes * 60 / SIM_SPEED,
so demos can compress the whole lifecycle into a few seconds. Every transition is one
transaction that locks the order row first."""
import asyncio
from datetime import timedelta

from sqlalchemy import select

from ..core.config import settings
from ..core.db import SessionLocal, utcnow
from ..models import Order, OrderEvent

STAGE_FLOW = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
# Assumption (documented in ARCHITECTURE.md): fixed simulated minutes per stage.
STAGE_MINUTES = {"PLACED": 2, "ACCEPTED": 3, "PREPARING": 5, "OUT_FOR_DELIVERY": 6}


def _delay_seconds(status: str) -> float | None:
    minutes = STAGE_MINUTES.get(status)
    return (minutes * 60 / settings.sim_speed) if minutes is not None else None


def schedule_next(order: Order, now=None) -> None:
    """Sets next_transition_at for order's current status; None once there is no next stage."""
    now = now or utcnow()
    delay = _delay_seconds(order.status)
    order.next_transition_at = (now + timedelta(seconds=delay)) if delay is not None else None


def _advance_locked(db, order: Order, force: bool = False) -> bool:
    """Caller must hold the row lock. Moves one stage forward if due (or forced)."""
    if order.status in ("DELIVERED", "CANCELLED"):
        return False
    if not force and (order.next_transition_at is None or order.next_transition_at > utcnow()):
        return False
    order.status = STAGE_FLOW[STAGE_FLOW.index(order.status) + 1]
    order.last_transition_at = utcnow()
    if order.status == "DELIVERED":
        order.delivered_at = order.last_transition_at
    db.add(OrderEvent(order_id=order.id, status=order.status))
    schedule_next(order)
    return True


def advance_one(db, order_id: str, *, user_id: str | None = None, force: bool = False) -> Order | None:
    """One transaction: lock the order, advance if due (or forced). None if not found/owned or not advanced."""
    q = select(Order).where(Order.id == order_id)
    if user_id is not None:
        q = q.where(Order.user_id == user_id)
    order = db.execute(q.with_for_update()).scalar_one_or_none()
    if not order:
        return None
    advanced = _advance_locked(db, order, force=force)
    db.commit()
    return order if advanced else None


def advance_due_orders(db) -> int:
    """Called by the background loop: advances every order whose next_transition_at has passed."""
    due_ids = db.scalars(select(Order.id).where(Order.next_transition_at.isnot(None),
                                                 Order.next_transition_at <= utcnow())).all()
    n = 0
    for oid in due_ids:
        order = db.execute(select(Order).where(Order.id == oid).with_for_update()).scalar_one_or_none()
        if order and _advance_locked(db, order):
            n += 1
    db.commit()
    return n


async def run_background_loop(stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        with SessionLocal() as db:
            advance_due_orders(db)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=settings.sim_tick_seconds)
        except asyncio.TimeoutError:
            pass
