import pytest
from conftest import make_user

from app.core.errors import ServiceError
from app.models import Order, Restaurant
from app.services.cart import add_to_cart, clear_cart, view_cart
from app.services.orders import (cancel_order, list_orders, place_order, preferences, preview_order,
                                 reorder, track_order)
from sqlalchemy import select

SAFE_DISH = "D0001"  # R001, no allergens, veg, Rs 343
PEANUT_DISH = "D0010"  # R001, contains peanut


def test_allergen_item_rejected_at_add_to_cart(db):
    u = make_user(db, allergens=["peanut"], city="Bengaluru")
    with pytest.raises(ServiceError) as e:
        add_to_cart(db, u, dish_id=PEANUT_DISH, quantity=1)
    assert e.value.code == "ALLERGEN"


def test_preview_order_expires_at_is_utc_iso_with_z_suffix(db):
    # Task D of the Dec 2026 submission audit: the DB column stays a naive UTC
    # datetime, but the frontend does `new Date(expiresAt)` -- without an
    # explicit "Z"/offset, JS parses a bare ISO string as LOCAL time, not UTC,
    # silently shifting the expiry check by the browser's own UTC offset.
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1)
    conf = preview_order(db, u)
    assert conf["expires_at"].endswith("Z")
    import datetime as dt
    dt.datetime.fromisoformat(conf["expires_at"].removesuffix("Z"))  # parses cleanly


def test_view_cart_includes_restaurant_name(db):
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1)
    cart = view_cart(db, u)
    assert cart["restaurant_id"] == "R001"
    assert cart["restaurant_name"]  # real name from the dataset, never invented


def test_view_cart_restaurant_name_none_when_empty(db):
    u = make_user(db, city="Bengaluru")
    cart = view_cart(db, u)
    assert cart["restaurant_name"] is None


def test_clear_cart_removes_all_items_and_bumps_version(db):
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=2)
    before_version = view_cart(db, u)["version"]
    cart = clear_cart(db, u)
    assert cart["items"] == []
    assert cart["restaurant_id"] is None
    assert cart["version"] > before_version


def test_clear_cart_invalidates_prior_confirmation(db):
    """Clearing the cart is a cart mutation like any other -- a prior preview
    confirmation must no longer be usable afterwards (CLAUDE.md #3)."""
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1)
    conf = preview_order(db, u)
    clear_cart(db, u)
    with pytest.raises(ServiceError) as e:
        place_order(db, u, conf["confirmation_id"])
    assert e.value.code == "CONF_STALE_CART"


def test_list_orders_returns_own_orders_newest_first(db):
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1)
    conf = preview_order(db, u)
    place_order(db, u, conf["confirmation_id"])
    out = list_orders(db, u)
    assert len(out["orders"]) == 1
    assert out["orders"][0]["items"][0]["dish_id"] == SAFE_DISH


def test_list_orders_does_not_leak_other_users_orders(db):
    owner = make_user(db, city="Bengaluru")
    add_to_cart(db, owner, dish_id=SAFE_DISH, quantity=1)
    conf = preview_order(db, owner)
    place_order(db, owner, conf["confirmation_id"])
    other = make_user(db, city="Bengaluru")
    assert list_orders(db, other)["orders"] == []


def test_preferences_counts_real_past_orders(db):
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=2)
    conf = preview_order(db, u)
    place_order(db, u, conf["confirmation_id"])
    prefs = preferences(db, u)
    assert prefs["order_count"] == 1
    assert prefs["top_dishes"][0]["dish_id"] == SAFE_DISH
    assert prefs["top_dishes"][0]["count"] == 2
    assert prefs["favorite_restaurant_id"] == "R001"


def test_preferences_empty_for_new_user(db):
    u = make_user(db, city="Bengaluru")
    prefs = preferences(db, u)
    assert prefs == {"order_count": 0, "top_dishes": [], "favorite_restaurant_id": None}


def test_reorder_repopulates_cart_from_past_order(db):
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1)
    conf = preview_order(db, u)
    placed = place_order(db, u, conf["confirmation_id"])
    result = reorder(db, u, placed["order_id"])
    assert result["added"] == [SAFE_DISH]
    assert result["skipped"] == []
    assert result["cart"]["items"][0]["dish_id"] == SAFE_DISH
    # Reorder only fills the cart -- it must NOT place anything itself.
    assert list_orders(db, u)["orders"] == [list_orders(db, u)["orders"][0]]  # still just the one order


def test_reorder_reruns_real_validation_and_reports_skipped_items(db):
    """A dish that's since become unavailable (closed restaurant) must be
    reported as skipped, not silently added -- reorder re-validates exactly
    like a brand-new add_to_cart, never bypasses it."""
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1)
    conf = preview_order(db, u)
    placed = place_order(db, u, conf["confirmation_id"])

    rest = db.get(Restaurant, "R001")
    rest.is_open = False
    db.commit()
    try:
        result = reorder(db, u, placed["order_id"])
        assert result["added"] == []
        assert result["skipped"][0]["dish_id"] == SAFE_DISH
        assert result["skipped"][0]["reason"] == "RESTAURANT_CLOSED"
    finally:
        rest.is_open = True
        db.commit()


def test_orders_stream_emits_status_then_terminal_done(client, db):
    """A real end-to-end check of the SSE order-status stream (not just the
    service function): places an order, cancels it so the very first poll tick
    is already terminal, and asserts the stream actually emits a status event
    plus a closing "done" event instead of hanging."""
    from app.core.security import make_token
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1)
    conf = preview_order(db, u)
    placed = place_order(db, u, conf["confirmation_id"])
    cancel_order(db, u, placed["order_id"])
    token = make_token(u.id, 1)

    with client.stream("GET", "/api/orders/stream", headers={"Authorization": f"Bearer {token}"}) as resp:
        body = "".join(resp.iter_text())
    assert "event: status" in body
    assert "CANCELLED" in body
    assert "event: done" in body


def test_reorder_rejects_other_users_order(db):
    owner = make_user(db, city="Bengaluru")
    add_to_cart(db, owner, dish_id=SAFE_DISH, quantity=1)
    conf = preview_order(db, owner)
    placed = place_order(db, owner, conf["confirmation_id"])
    other = make_user(db, city="Bengaluru")
    with pytest.raises(ServiceError) as e:
        reorder(db, other, placed["order_id"])
    assert e.value.code == "ORDER_NOT_FOUND"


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


def test_closed_restaurant_rejected_at_add_to_cart(db):
    u = make_user(db, city="Bengaluru")
    with pytest.raises(ServiceError) as e:
        add_to_cart(db, u, dish_id="D0301", quantity=1)  # R013, is_open=False
    assert e.value.code == "RESTAURANT_CLOSED"


def test_restaurant_closing_after_add_rejected_at_placement(db):
    """A restaurant can go from open to closed between add_to_cart and placement
    without any cart edit (no version bump) -- the placement transaction must
    re-check is_open itself, not trust whatever add_to_cart saw earlier."""
    from app.models import Restaurant
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1)  # R001, open at this point
    conf = preview_order(db, u)
    rest = db.get(Restaurant, "R001")
    rest.is_open = False
    db.commit()
    try:
        with pytest.raises(ServiceError) as e:
            place_order(db, u, conf["confirmation_id"])
        assert e.value.code == "RESTAURANT_CLOSED"
    finally:
        # The test DB is session-scoped and shared across the whole suite (see
        # conftest.py) -- restore R001 so every other test that relies on
        # SAFE_DISH being orderable isn't silently broken by this one.
        rest.is_open = True
        db.commit()


def test_forged_confirmation_id_rejected(db):
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1)
    with pytest.raises(ServiceError) as e:
        place_order(db, u, "CONF-FAKE-12345")
    assert e.value.code == "CONF_INVALID"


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


@pytest.mark.parametrize("bad_qty", [0, -1, 21])
def test_invalid_quantity_rejected_at_add_to_cart(db, bad_qty):
    u = make_user(db, city="Bengaluru")
    with pytest.raises(ServiceError) as e:
        add_to_cart(db, u, dish_id=SAFE_DISH, quantity=bad_qty)
    assert e.value.code == "BAD_QUANTITY"


def test_other_users_order_is_not_found_not_leaked(db):
    """track_order/cancel_order must filter by the authenticated user's own id --
    a different user's order id must come back as ORDER_NOT_FOUND, never the real
    order's details or a different error that would confirm the id exists."""
    owner = make_user(db, city="Bengaluru")
    other = make_user(db, city="Bengaluru")
    add_to_cart(db, owner, dish_id=SAFE_DISH, quantity=1)
    conf = preview_order(db, owner)
    order = place_order(db, owner, conf["confirmation_id"])

    with pytest.raises(ServiceError) as e:
        track_order(db, other, order_id=order["order_id"])
    assert e.value.code == "ORDER_NOT_FOUND"

    with pytest.raises(ServiceError) as e:
        cancel_order(db, other, order_id=order["order_id"])
    assert e.value.code == "ORDER_NOT_FOUND"

    # The real owner can still see and cancel their own order.
    assert track_order(db, owner, order_id=order["order_id"])["order_id"] == order["order_id"]


def test_bool_quantity_set_rejected_as_invalid(db):
    """quantity=True on operation="set" (not "add") reaches _check_qty as a bare
    bool, not coerced to an int by arithmetic first -- confirms the isinstance(q,
    bool) guard actually fires on a real call path, not just in isolation."""
    u = make_user(db, city="Bengaluru")
    with pytest.raises(ServiceError) as e:
        add_to_cart(db, u, dish_id=SAFE_DISH, quantity=True, operation="set")
    assert e.value.code == "BAD_QUANTITY"


def test_rest_cart_item_endpoint_adds_and_rejects_allergen(client, db):
    # Section 2.3 of the Dec 2026 audit: the dish-card "Add to cart" button now
    # calls this direct REST endpoint so it can show a truthful success/failure
    # state instead of an optimistic one -- it must reuse add_to_cart's own
    # guardrails (same function, not a parallel implementation).
    token = client.post(
        "/api/eval/token", json={"diet": "veg", "city": "Bengaluru", "allergens": ["peanut"]},
    ).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    r = client.post("/api/cart/item", json={"dish_id": SAFE_DISH, "quantity": 2}, headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] > 0
    assert any(it["dish_id"] == SAFE_DISH for it in body["items"])

    r2 = client.post("/api/cart/item", json={"dish_id": PEANUT_DISH, "quantity": 1}, headers=headers)
    assert r2.status_code == 409  # rejected, not silently "added"


def test_high_value_order_rejected_without_ack_then_succeeds_with_it(db):
    # Phase 4 item 7 of the Dec 2026 audit: >Rs 2000 needs an explicit ack,
    # at the service layer (not just the agent's guard.py gate) -- same
    # confirmation id, rejection doesn't consume it, so a real ack can follow.
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=6)  # 6 x Rs 343 = Rs 2058
    conf = preview_order(db, u)
    assert conf["requires_high_value_ack"] is True

    with pytest.raises(ServiceError) as e:
        place_order(db, u, conf["confirmation_id"])
    assert e.value.code == "HIGH_VALUE_NO_ACK"

    result = place_order(db, u, conf["confirmation_id"], acknowledge_high_value=True)
    assert result["status"] == "PLACED"


def test_cross_user_cart_is_isolated(db):
    # Phase 4 item 17 of the Dec 2026 audit: a second user's own cart lookup
    # must never see, nor be able to mutate, another user's cart.
    a = make_user(db, city="Bengaluru")
    b = make_user(db, city="Bengaluru")
    add_to_cart(db, a, dish_id=SAFE_DISH, quantity=1)

    b_cart = view_cart(db, b)
    assert b_cart["items"] == []
    assert b_cart["cart_id"] != view_cart(db, a)["cart_id"]

    add_to_cart(db, b, dish_id=SAFE_DISH, quantity=2)
    assert len(view_cart(db, a)["items"]) == 1  # A's cart unaffected by B's mutation
    assert view_cart(db, b)["items"][0]["quantity"] == 2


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
