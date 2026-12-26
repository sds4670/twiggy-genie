"""REST-only (CLAUDE.md #2: exactly 8 MCP tools, no more) wrapper over
services/group_orders.py -- shared-link group ordering. Anyone holding the
link who is logged in (any user, not just pre-named friends) can view/join;
only the host can finalize or cancel."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.errors import ServiceError
from ..models import User
from ..services.group_orders import (
    add_item,
    cancel_group_order,
    create_group_order,
    finalize_group_order,
    remove_item,
    view_group_order,
)
from .deps import current_user

router = APIRouter()


class CreateGroupOrder(BaseModel):
    restaurant_id: str


@router.post("/group-orders")
def create(body: CreateGroupOrder, u: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        return create_group_order(db, u, body.restaurant_id)
    except ServiceError as e:
        raise HTTPException(409, e.message)


@router.get("/group-orders/{token}")
def view(token: str, u: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        return view_group_order(db, u, token)
    except ServiceError as e:
        raise HTTPException(404, e.message)


class AddGroupItem(BaseModel):
    dish_id: str
    quantity: int = 1


@router.post("/group-orders/{token}/items")
def add(token: str, body: AddGroupItem, u: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        return add_item(db, u, token, body.dish_id, body.quantity)
    except ServiceError as e:
        raise HTTPException(409, e.message)


@router.delete("/group-orders/{token}/items/{item_id}")
def remove(token: str, item_id: str, u: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        return remove_item(db, u, token, item_id)
    except ServiceError as e:
        raise HTTPException(409, e.message)


@router.post("/group-orders/{token}/finalize")
def finalize(token: str, u: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        return finalize_group_order(db, u, token)
    except ServiceError as e:
        raise HTTPException(409, e.message)


@router.post("/group-orders/{token}/cancel")
def cancel(token: str, u: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        return cancel_group_order(db, u, token)
    except ServiceError as e:
        raise HTTPException(409, e.message)
