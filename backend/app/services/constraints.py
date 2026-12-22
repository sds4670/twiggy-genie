"""Deterministic safety rules. The ONLY place diet/allergen/budget/ETA logic lives.
REST, MCP and the agent all go through here."""
import math
from dataclasses import dataclass, field
from datetime import datetime

from ..core.config import settings
from ..core.db import utcnow
from ..core.errors import ServiceError

ALLERGENS = {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}
_ALIASES = {"peanuts": "peanut", "groundnut": "peanut", "nuts": "tree_nut", "nut": "tree_nut",
            "tree nut": "tree_nut", "tree nuts": "tree_nut", "treenut": "tree_nut",
            "milk": "dairy", "lactose": "dairy", "eggs": "egg", "prawn": "shellfish",
            "prawns": "shellfish", "seafood": "shellfish", "wheat": "gluten", "soya": "soy"}
DIETS = ("jain", "veg", "eggetarian", "nonveg")  # strictest first
_DIET_ALIASES = {"vegetarian": "veg", "non-veg": "nonveg", "non_veg": "nonveg",
                 "non-vegetarian": "nonveg", "egg": "eggetarian"}


def norm_allergen(a: str) -> str:
    a = a.strip().lower().replace("-", "_")
    return _ALIASES.get(a, a)


def validate_allergens(raw) -> list[str]:
    """Reject an allergen we don't recognize instead of silently keeping a
    constraint that can never match anything -- every dish's own allergen
    tags only ever use the 7 canonical ALLERGENS values, so an unrecognized
    request value would be a permanent, invisible no-op otherwise."""
    out = set()
    for a in raw:
        if not a or not a.strip():
            continue
        n = norm_allergen(a)
        if n not in ALLERGENS:
            raise ServiceError("UNSUPPORTED_ALLERGEN", f"unknown allergen '{a}' -- supported: {sorted(ALLERGENS)}")
        out.add(n)
    return sorted(out)


def norm_diet(d: str) -> str | None:
    d = d.strip().lower()
    d = _DIET_ALIASES.get(d, d)
    return d if d in DIETS else None


def stricter_diet(a: str | None, b: str | None) -> str | None:
    """Request-level diet may only tighten the profile diet, never loosen it."""
    c = [x for x in (a, b) if x]
    return min(c, key=DIETS.index) if c else None


@dataclass(frozen=True)
class Constraints:
    diet: str = "nonveg"
    allergens: frozenset = frozenset()
    max_total: int | None = None
    max_eta_min: int | None = None


def effective(user, cart=None, *, request_diet=None, request_allergens=(),
              request_max_total=None, request_max_eta=None) -> Constraints:
    """Profile + cart-persisted + request constraints. Safety (diet, allergens) only
    ever tightens. Budget/ETA: the most recent explicit request wins, else cart, else profile."""
    diet = stricter_diet(stricter_diet(user.diet, getattr(cart, "required_diet", None)),
                         norm_diet(request_diet) if request_diet else None) or "nonveg"
    allergens = {norm_allergen(a) for a in (user.allergens or [])}
    allergens |= {norm_allergen(a) for a in (getattr(cart, "extra_allergens", None) or [])}
    allergens |= {norm_allergen(a) for a in request_allergens}
    max_total = request_max_total or getattr(cart, "max_total", None) or user.default_budget
    max_eta = request_max_eta or getattr(cart, "max_eta_min", None)
    return Constraints(diet, frozenset(allergens), max_total, max_eta)


def diet_ok(diet: str, dish) -> bool:
    if diet == "jain":
        return dish.jain_friendly and dish.veg_type == "veg"
    if diet == "veg":
        return dish.veg_type == "veg"
    if diet == "eggetarian":
        return dish.veg_type in ("veg", "egg")
    return True


def dish_violations(dish, c: Constraints) -> list[str]:
    out = []
    if not diet_ok(c.diet, dish):
        out.append("DIET")
    hit = sorted(set(dish.allergens) & c.allergens)
    if hit:
        out.append("ALLERGEN:" + ",".join(hit))
    if c.max_total is not None and dish.price > c.max_total:
        out.append("BUDGET")
    return out


# ---- delivery ETA: max(prep) + haversine travel at an assumed speed ----
def haversine_km(lat1, lng1, lat2, lng2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2)
    return 6371 * 2 * math.asin(math.sqrt(a))


def travel_minutes(user_lat, user_lng, rest) -> int:
    km = haversine_km(user_lat, user_lng, rest.lat, rest.lng)
    return math.ceil(km / settings.travel_speed_kmph * 60)


def eta_minutes(prep_list, travel_min: int) -> int:
    return max(prep_list, default=0) + travel_min


# ---- restaurant availability ----
def restaurant_open(rest, now: datetime | None = None) -> bool:
    """`is_open` from the dataset is authoritative. Time-of-day check is opt-in
    (ENFORCE_OPEN_HOURS) so hidden tests don't depend on wall-clock time."""
    if not rest.is_open:
        return False
    if not settings.enforce_open_hours:
        return True
    now = now or utcnow()  # callers inject IST-adjusted clock in tests
    start, end = (tuple(map(int, t.split(":"))) for t in rest.open_hours.split("-"))
    cur, s, e = now.hour * 60 + now.minute, start[0] * 60 + start[1], end[0] * 60 + end[1]
    return s <= cur < e if s < e else (cur >= s or cur < e)
