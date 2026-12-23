"""Time-of-day (IST) recommendation signal. Pure, deterministic, additive-only: a
small ranking boost for dishes that match the current meal slot, layered on top of
search.py's existing hard filters. Never a filter itself -- a slot mismatch never
removes a dish or restaurant, it just ranks slightly lower among otherwise-equal
results, so it can never override a diet/allergen/budget/ETA constraint."""
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

# (start_hour, end_hour) in IST, end exclusive. Falls back to "lunch" outside all
# windows (late night) rather than leaving the signal undefined.
_SLOT_WINDOWS = (
    ("breakfast", 6, 11),
    ("lunch", 11, 16),
    ("snack", 16, 19),
    ("dinner", 19, 23),
)

# Keyword hints in cuisine/dish name -> meal slot, drawn only from the dataset's own
# existing cuisine/dish-name text (never a separate invented catalogue field).
_SLOT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "breakfast": ("dosa", "idli", "idly", "poha", "upma", "paratha", "sandwich", "omelette",
                 "breakfast", "vada", "uttapam", "cereal", "porridge"),
    "lunch": ("thali", "biryani", "curry", "rice", "meal", "lunch"),
    "snack": ("chaat", "samosa", "pakora", "snack", "tea", "chai", "momo", "roll", "cutlet",
             "vada pav", "bhel"),
    "dinner": ("dinner", "tandoori", "kebab", "butter chicken", "biryani", "curry"),
}


def current_ist_meal_slot(now: datetime | None = None) -> str:
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    for slot, start, end in _SLOT_WINDOWS:
        if start <= now.hour < end:
            return slot
    return "lunch"


def meal_slot_boost(slot: str, cuisine: str, dish_name: str) -> float:
    """0.0 if no match or an unknown slot; a small positive boost (never negative,
    never a filter) when the dish/cuisine text hints at the current meal slot."""
    hay = f"{cuisine} {dish_name}".lower()
    return 1.0 if any(kw in hay for kw in _SLOT_KEYWORDS.get(slot, ())) else 0.0
