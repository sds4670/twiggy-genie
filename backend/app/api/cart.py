"""Thin REST wrapper over services/cart.py, for the frontend's cart panel. The
agent talks to the same logic via MCP; this is just a convenience for plain HTTP
(the "Clear cart" button) -- no new business rule, no new MCP tool (CLAUDE.md #2:
exactly 8)."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.errors import ServiceError
from ..models import User
from ..services.cart import add_to_cart, clear_cart, view_cart
from .deps import current_user

router = APIRouter()


@router.get("/cart")
def view(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return view_cart(db, u)


@router.post("/cart/clear")
def clear(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return clear_cart(db, u)


class AddItem(BaseModel):
    dish_id: str
    quantity: int = 1
    operation: str = "add"
    replace_dish_id: str | None = None


@router.post("/cart/item")
def add_item(body: AddItem, u: User = Depends(current_user), db: Session = Depends(get_db)):
    """A direct, synchronous path for a structured UI action on an already-known
    dish_id (e.g. a dish card's "Add to cart" button) so it can show a true
    pending/succeeded/failed state without round-tripping through the LLM agent.
    Same service function the agent's MCP add_to_cart tool calls -- no new rule,
    no new MCP tool, every diet/allergen/budget/open-restaurant check still runs."""
    try:
        return add_to_cart(db, u, dish_id=body.dish_id, quantity=body.quantity,
                            operation=body.operation, replace_dish_id=body.replace_dish_id)
    except ServiceError as e:
        raise HTTPException(409, e.message)
