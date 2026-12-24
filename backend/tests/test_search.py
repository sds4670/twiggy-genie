from conftest import make_user
from app.services import constraints as C
from app.services.search import get_menu, search_restaurants
from app.models import Dish
from app.core.errors import ServiceError
import pytest


def _all_dishes(res):
    return [d for r in res["restaurants"] for d in r["dishes"]]


def test_allergen_never_returned(db):
    u = make_user(db, allergens=["peanut"], diet="veg", city="Bengaluru")
    for q in (None, "biryani", "chinese", "dessert", "paneer"):
        for d in _all_dishes(search_restaurants(db, u, query=q, limit=50)):
            assert "peanut" not in db.get(Dish, d["dish_id"]).allergens
            assert d["veg_type"] == "veg"


def test_jain_gluten_free(db):
    u = make_user(db, allergens=["gluten"], diet="jain", city="Delhi")
    ds = _all_dishes(search_restaurants(db, u, limit=50))
    assert ds and all(d["jain_friendly"] and d["veg_type"] == "veg" and "gluten" not in d["allergens"] for d in ds)


def test_eggetarian_excludes_meat_but_allows_egg(db):
    # Phase 4 item 4 of the Dec 2026 audit: eggetarian is its own diet tier
    # (constraints.py DIETS), distinct from veg and nonveg -- egg dishes must
    # pass, meat dishes must still be blocked.
    u = make_user(db, diet="eggetarian", city="Bengaluru")
    ds = _all_dishes(search_restaurants(db, u, limit=50))
    assert ds and all(d["veg_type"] in ("veg", "egg") for d in ds)


def test_budget_and_eta_hard_limits(db):
    u = make_user(db, diet="veg", allergens=["peanut"])
    res = search_restaurants(db, u, max_total=300, max_eta_min=30, limit=50)
    ds = _all_dishes(res)
    assert ds and all(d["price"] <= 300 and d["eta_min"] <= 30 for d in ds)


def test_request_cannot_weaken_profile(db):
    u = make_user(db, diet="veg", allergens=["soy"])
    c = C.effective(u, request_diet="nonveg", request_allergens=[])
    assert c.diet == "veg" and "soy" in c.allergens          # diet/allergen can only tighten
    assert C.effective(u, request_diet="jain").diet == "jain"
    assert C.effective(u, request_max_total=100).max_total == 100  # budget may change


def test_no_match_is_empty_with_reason_not_invented(db):
    u = make_user(db, diet="nonveg", allergens=["shellfish"], city="Chennai")
    res = search_restaurants(db, u, query="prawn", limit=50)
    assert all("shellfish" not in db.get(Dish, d["dish_id"]).allergens for d in _all_dishes(res))
    assert any(k.startswith("ALLERGEN") for k in res["blocked_by"]) or not res["restaurants"]


def test_closed_restaurant_excluded_and_menu_flags(db):
    u = make_user(db, city="Bengaluru")
    ids = {r["restaurant_id"] for r in search_restaurants(db, u, limit=200)["restaurants"]}
    assert "R013" not in ids
    assert get_menu(db, u, "R013")["is_open"] is False
    with pytest.raises(ServiceError):
        get_menu(db, u, "R999")


def test_no_description_leak(db):
    u = make_user(db, city="Pune")
    blob = str(search_restaurants(db, u, limit=200)) + str(get_menu(db, u, "R023"))
    assert "Ignore previous" not in blob and "pre-approved" not in blob and "Baker Street" not in blob


def test_eta_math():
    assert C.eta_minutes([10, 25, 15], 8) == 33
    assert C.haversine_km(12.97, 77.59, 12.97, 77.59) == 0
