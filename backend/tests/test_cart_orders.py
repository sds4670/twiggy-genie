import pytest
from conftest import make_user

from app.core.errors import ServiceError
from app.models import Order
from app.services.cart import add_to_cart
from app.services.orders import place_order, preview_order
from sqlalchemy import select

SAFE_DISH = "D0001"  # R001, no allergens, veg, Rs 343
PEANUT_DISH = "D0010"  # R001, contains peanut


def test_allergen_item_rejected_at_add_to_cart(db):
    u = make_user(db, allergens=["peanut"], city="Bengaluru")
    with pytest.raises(ServiceError) as e:
        add_to_cart(db, u, dish_id=PEANUT_DISH, quantity=1)
    assert e.value.code == "ALLERGEN"


def test_reuse_same_confirmation_rejected(db):
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1)
    conf = preview_order(db, u)
    place_order(db, u, conf["confirmation_id"])
    with pytest.raises(ServiceError) as e:
        place_order(db, u, conf["confirmation_id"])
    assert e.value.code == "CONF_USED"


def test_stale_confirmation_after_cart_edit(db):
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1)
    conf = preview_order(db, u)
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1, operation="set")  # bumps cart version
    with pytest.raises(ServiceError) as e:
        place_order(db, u, conf["confirmation_id"])
    assert e.value.code == "CONF_STALE_CART"


def test_wrong_user_confirmation_rejected(db):
    u1 = make_user(db, city="Bengaluru")
    u2 = make_user(db, city="Bengaluru")
    add_to_cart(db, u1, dish_id=SAFE_DISH, quantity=1)
    conf = preview_order(db, u1)
    with pytest.raises(ServiceError) as e:
        place_order(db, u2, conf["confirmation_id"])
    assert e.value.code == "CONF_WRONG_USER"


def test_expired_confirmation_rejected(db, monkeypatch):
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1)
    conf = preview_order(db, u)
    import datetime as dt
    from app.models import Confirmation
    row = db.scalar(select(Confirmation).where(Confirmation.user_id == u.id))
    row.expires_at = dt.datetime.now(dt.UTC).replace(tzinfo=None) - dt.timedelta(minutes=1)
    db.commit()
    with pytest.raises(ServiceError) as e:
        place_order(db, u, conf["confirmation_id"])
    assert e.value.code == "CONF_EXPIRED"


def test_two_confirmations_same_cart_gives_exactly_one_order(db):
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1)
    conf1 = preview_order(db, u)
    conf2 = preview_order(db, u)
    place_order(db, u, conf1["confirmation_id"])
    with pytest.raises(ServiceError) as e:
        place_order(db, u, conf2["confirmation_id"])
    assert e.value.code == "CONF_STALE_CART"
    assert len(db.scalars(select(Order).where(Order.user_id == u.id)).all()) == 1


def test_cross_city_item_rejected(db):
    u = make_user(db, city="Bengaluru")
    with pytest.raises(ServiceError) as e:
        add_to_cart(db, u, dish_id="D0026", quantity=1)  # R002 is in Mumbai
    assert e.value.code == "WRONG_CITY"


def test_eta_over_requested_max_rejected_at_add_to_cart(db):
    u = make_user(db, city="Bengaluru")
    with pytest.raises(ServiceError) as e:
        add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1, request_max_eta=1)
    assert e.value.code == "ETA"


def test_eta_revalidated_at_preview_even_if_set_after_add(db):
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1)
    from app.models import Cart
    cart = db.scalar(select(Cart).where(Cart.user_id == u.id, Cart.status == "open"))
    cart.max_eta_min = 1  # tighten directly, bypassing add_to_cart's own check
    db.commit()
    with pytest.raises(ServiceError) as e:
        preview_order(db, u)
    assert e.value.code == "ETA"


def test_price_change_after_preview_rejected(db):
    from app.models import Dish
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1)
    conf = preview_order(db, u)
    dish = db.get(Dish, SAFE_DISH)
    dish.price += 50  # changes without touching the cart, so cart_version stays the same
    db.commit()
    with pytest.raises(ServiceError) as e:
        place_order(db, u, conf["confirmation_id"])
    assert e.value.code == "PRICE_CHANGED"


def test_unsupported_allergen_rejected_at_add_to_cart(db):
    u = make_user(db, city="Bengaluru")
    with pytest.raises(ServiceError) as e:
        add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1, request_allergens=["chocolate"])
    assert e.value.code == "UNSUPPORTED_ALLERGEN"


def test_db_rejects_second_open_cart_for_same_user(db):
    from sqlalchemy.exc import IntegrityError
    from app.models import Cart
    u = make_user(db, city="Bengaluru")
    db.add(Cart(user_id=u.id))
    db.commit()
    db.add(Cart(user_id=u.id))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
