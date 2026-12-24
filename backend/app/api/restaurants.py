"""Thin REST wrapper over services/search.py, for structured frontend filter
controls (cuisine/budget/rating/spice/ETA) that already know exactly what
they want -- no LLM turn needed to interpret a dropdown or slider. The agent
talks to the same services/search.py functions via its search_restaurants/
get_menu MCP tools; this is the same business logic, a second thin adapter,
never a parallel reimplementation (CLAUDE.md #1, #2: exactly 8 MCP tools,
this adds none)."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.errors import ServiceError
from ..models import User
from ..services.search import get_menu, search_restaurants
from .deps import current_user

router = APIRouter()


@router.get("/restaurants/search")
def search(
    query: str | None = None,
    cuisine: str | None = None,
    max_price: int | None = None,
    max_eta_min: int | None = None,
    min_rating: float | None = None,
    spice: int | None = None,
    diet: str | None = None,
    exclude_allergens: str | None = None,  # comma-separated
    limit: int = 10,
    u: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    allergens = [a.strip() for a in exclude_allergens.split(",") if a.strip()] if exclude_allergens else ()
    try:
        return search_restaurants(db, u, query=query, cuisine=cuisine, max_total=max_price,
                                   max_eta_min=max_eta_min, min_rating=min_rating, spice_level=spice,
                                   diet=diet, exclude_allergens=allergens, limit=limit)
    except ServiceError as e:
        raise HTTPException(409, e.message)


@router.get("/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, u: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        return get_menu(db, u, restaurant_id)
    except ServiceError as e:
        raise HTTPException(404, e.message)
