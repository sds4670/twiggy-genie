"""search_restaurants + get_menu. Hard filters first, then soft ranking.
Never returns restaurant description text (untrusted)."""
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.errors import ServiceError
from ..models import Dish, Restaurant, User
from . import constraints as C
from .time_of_day import current_ist_meal_slot, meal_slot_boost


def user_location(db: Session, user: User) -> tuple[float, float]:
    if user.lat is not None and user.lng is not None:
        return user.lat, user.lng
    rows = db.execute(select(Restaurant.lat, Restaurant.lng).where(Restaurant.city == user.city)).all()
    if not rows:
        raise ServiceError("UNKNOWN_CITY", f"No restaurants in {user.city}")
    return sum(r[0] for r in rows) / len(rows), sum(r[1] for r in rows) / len(rows)


def _dish_view(d: Dish, eta: int) -> dict:
    return {"dish_id": d.id, "name": d.name, "price": d.price, "veg_type": d.veg_type,
            "jain_friendly": d.jain_friendly, "spice_level": d.spice_level,
            "allergens": d.allergens, "prep_minutes": d.prep_minutes, "rating": d.rating,
            "eta_min": eta}


def _matches(text_tokens, d: Dish, r: Restaurant) -> bool:
    hay = f"{d.name} {r.name} {r.cuisine}".lower()
    return all(t in hay for t in text_tokens)


def search_restaurants(db: Session, user: User, *, query: str | None = None,
                       cuisine: str | None = None, max_total: int | None = None,
                       max_eta_min: int | None = None, min_rating: float | None = None,
                       spice_level: int | None = None, diet: str | None = None,
                       exclude_allergens=(), city: str | None = None, limit: int = 5,
                       cart=None) -> dict:
    if exclude_allergens:
        exclude_allergens = C.validate_allergens(exclude_allergens)
    c = C.effective(user, cart, request_diet=diet, request_allergens=exclude_allergens,
                    request_max_total=max_total, request_max_eta=max_eta_min)
    lat, lng = user_location(db, user)
    tokens = [t for t in (query or "").lower().split() if t]
    rests = db.scalars(select(Restaurant).where(Restaurant.city == (city or user.city))).all()
    by_rest, blocked = [], Counter()
    for r in rests:
        if not C.restaurant_open(r):
            continue
        if cuisine and cuisine.lower() not in r.cuisine.lower():
            continue
        if min_rating and r.rating < min_rating:
            continue
        travel = C.travel_minutes(lat, lng, r)
        ok = []
        for d in db.scalars(select(Dish).where(Dish.restaurant_id == r.id)):
            if tokens and not _matches(tokens, d, r):
                continue
            v = C.dish_violations(d, c)
            eta = C.eta_minutes([d.prep_minutes], travel)
            if c.max_eta_min is not None and eta > c.max_eta_min:
                v.append("ETA")
            if v:
                blocked.update(x.split(":")[0] + (":" + x.split(":")[1] if ":" in x else "") for x in v)
                continue
            ok.append((d, eta))
        if ok:
            by_rest.append((r, ok))

    meal_slot = current_ist_meal_slot()

    def score(d: Dish, r: Restaurant) -> float:  # soft preferences, applied after hard filters
        s = d.rating + r.rating * 0.5
        if spice_level:
            s -= abs(d.spice_level - spice_level) * 0.7
        # Small, additive-only time-of-day nudge (never a filter -- CLAUDE.md #4-style
        # invariant for this signal: it can rank but never override a hard constraint).
        s += meal_slot_boost(meal_slot, r.cuisine, d.name) * 0.3
        return s

    ranked = []
    for r, ok in by_rest:
        ok.sort(key=lambda t: (-score(t[0], r), t[0].id))
        ranked.append((score(ok[0][0], r), r, ok))
    ranked.sort(key=lambda t: (-t[0], t[1].id))
    return {
        "applied_constraints": {"diet": c.diet, "allergens": sorted(c.allergens),
                                "max_total": c.max_total, "max_eta_min": c.max_eta_min},
        "restaurants": [{"restaurant_id": r.id, "name": r.name, "cuisine": r.cuisine,
                         "rating": r.rating, "price_band": r.price_band,
                         "dishes": [_dish_view(d, e) for d, e in ok[:3]]}
                        for _, r, ok in ranked[:limit]],
        "blocked_by": dict(blocked),  # lets the agent explain refusals honestly
    }


def get_menu(db: Session, user: User, restaurant_id: str, cart=None) -> dict:
    r = db.get(Restaurant, restaurant_id)
    if not r:
        raise ServiceError("RESTAURANT_NOT_FOUND", f"No restaurant {restaurant_id}")
    c = C.effective(user, cart)
    lat, lng = user_location(db, user)
    travel = C.travel_minutes(lat, lng, r)
    items = []
    for d in db.scalars(select(Dish).where(Dish.restaurant_id == r.id).order_by(Dish.id)):
        v = C.dish_violations(d, C.Constraints(c.diet, c.allergens))  # budget is cart-level
        items.append({**_dish_view(d, C.eta_minutes([d.prep_minutes], travel)),
                      "available": True, "eligible": not v and C.restaurant_open(r),
                      "blocked_reasons": v})
    return {"restaurant_id": r.id, "name": r.name, "cuisine": r.cuisine, "rating": r.rating,
            "is_open": C.restaurant_open(r), "items": items}
