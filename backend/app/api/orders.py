"""Thin REST wrapper over services/orders.py, for the frontend's order-tracking panel.
The agent talks to the same logic via MCP; this is just a convenience for plain HTTP."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.errors import ServiceError
from ..models import User
from ..services.orders import cancel_order, track_order
from .deps import current_user

router = APIRouter()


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
