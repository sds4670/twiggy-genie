"""Thin REST wrapper over services/cart.py, for the frontend's cart panel. The
agent talks to the same logic via MCP; this is just a convenience for plain HTTP
(the "Clear cart" button) -- no new business rule, no new MCP tool (CLAUDE.md #2:
exactly 8)."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..models import User
from ..services.cart import clear_cart, view_cart
from .deps import current_user

router = APIRouter()


@router.get("/cart")
def view(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return view_cart(db, u)


@router.post("/cart/clear")
def clear(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return clear_cart(db, u)
