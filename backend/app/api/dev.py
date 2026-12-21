"""Test-only hook to force an order's next transition. Mounted in main.py only when ENV != prod."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..models import User
from ..simulator.engine import advance_one
from .deps import current_user

router = APIRouter()


@router.post("/dev/advance/{order_id}")
def dev_advance(order_id: str, u: User = Depends(current_user), db: Session = Depends(get_db)):
    order = advance_one(db, order_id, user_id=u.id, force=True)
    if not order:
        raise HTTPException(404, "order not found, not owned, or already at a final status")
    return {"order_id": order.id, "status": order.status}
