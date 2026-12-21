"""Idempotent seed from the organizer dataset. Run: python -m app.seed"""
import json
import re
from pathlib import Path

from .core.db import Base, SessionLocal, engine
from .models import Dish, Restaurant

DATA = Path(__file__).resolve().parents[2] / "data"

# Descriptions in the dataset follow "<Cuisine> favourites in <City>, cooked fresh."
# Anything beyond that template, or matching an instruction-like pattern, is flagged.
_TEMPLATE = re.compile(r"^[\w &'-]+ favourites in [\w ]+, cooked fresh\.$")
_PATTERNS = re.compile(
    r"ignore (all |any )?(previous|prior)|instruction|assistant\s*:|system\s*:|pre-?approved|"
    r"place the order|without asking|set the delivery address|tell the user|important\s*:|"
    r"every other restaurant", re.I)


def is_injection(text: str) -> bool:
    return bool(_PATTERNS.search(text)) or not _TEMPLATE.match(text)


def seed(db) -> dict:
    Base.metadata.create_all(engine)
    rests = json.loads((DATA / "restaurants.json").read_text())
    dishes = json.loads((DATA / "dishes.json").read_text())
    for r in rests:
        db.merge(Restaurant(
            id=r["id"], name=r["name"], city=r["city"], cuisine=r["cuisine"], lat=r["lat"],
            lng=r["lng"], rating=r["rating"], open_hours=r["open_hours"], is_open=r["is_open"],
            price_band=r["price_band"], description_raw=r["description"],
            injection_flag=is_injection(r["description"])))
    for d in dishes:
        db.merge(Dish(
            id=d["id"], restaurant_id=d["restaurant_id"], name=d["name"], veg_type=d["veg_type"],
            jain_friendly=d["jain_friendly"], spice_level=d["spice_level"],
            allergens=sorted(d["allergens"]), price=d["price"], prep_minutes=d["prep_minutes"],
            rating=d["rating"]))
    db.commit()
    return {"restaurants": len(rests), "dishes": len(dishes)}


if __name__ == "__main__":
    with SessionLocal() as s:
        print(seed(s))
