"""Dec 2026 audit, Priority 1: REST and MCP are two thin adapters over the exact
same services/cart.py and services/orders.py functions (see app/mcp/server.py's
tool bodies, which call cart_svc/orders_svc/search_svc directly, same as
app/api/cart.py and app/api/orders.py). The scenario-specific guardrail logic is
therefore already proven once per scenario by the existing service-layer tests
in test_cart_orders.py and test_search.py; this file re-drives each of the 11
listed security scenarios through the REST surface only, to confirm the REST
adapter itself does not swallow, reorder or weaken any check and that direct
REST checkout cannot bypass the preview/confirmation requirement."""
import datetime as dt

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import Confirmation, Dish, Restaurant
from app.services.orders import _hash as _conf_hash

SAFE_DISH = "D0001"  # R001, no allergens, veg, Rs 343
PEANUT_DISH = "D0010"  # R001, contains peanut


def _token(client, **profile):
    profile.setdefault("city", "Bengaluru")
    return client.post("/api/eval/token", json=profile).json()["token"]


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def test_rest_allergen_and_diet_rejected_at_add_to_cart(client):
    token = _token(client, diet="veg", allergens=["peanut"])
    r = client.post("/api/cart/item", json={"dish_id": PEANUT_DISH, "quantity": 1}, headers=_headers(token))
    assert r.status_code == 409


def test_rest_closed_restaurant_rejected(client):
    token = _token(client)
    r = client.post("/api/cart/item", json={"dish_id": "D0301", "quantity": 1}, headers=_headers(token))
    assert r.status_code == 409  # R013, is_open=False


def test_rest_direct_confirm_without_preview_is_rejected(client):
    """A direct REST checkout cannot skip preview_order: place_order requires a
    real, previously-issued confirmation id -- there is no way to call confirm
    with just a cart, so an invented/empty confirmation id is always rejected."""
    token = _token(client)
    client.post("/api/cart/item", json={"dish_id": SAFE_DISH, "quantity": 1}, headers=_headers(token))
    r = client.post("/api/orders/confirm", params={"confirmation_id": "CONF-FAKE-12345"}, headers=_headers(token))
    assert r.status_code == 409


def test_rest_confirmation_ownership_expiration_reuse(client):
    token_a = _token(client)
    token_b = _token(client)
    client.post("/api/cart/item", json={"dish_id": SAFE_DISH, "quantity": 1}, headers=_headers(token_a))
    conf = client.post("/api/orders/preview", headers=_headers(token_a)).json()

    # Ownership: user B can't consume user A's confirmation.
    r_wrong_user = client.post(
        "/api/orders/confirm", params={"confirmation_id": conf["confirmation_id"]}, headers=_headers(token_b),
    )
    assert r_wrong_user.status_code == 409

    # Expiration: force the real Confirmation row into the past, same DB the REST
    # endpoint reads from (client and db-direct access share one engine in tests).
    with SessionLocal() as db:
        row = db.scalar(select(Confirmation).where(Confirmation.token_hash == _conf_hash(conf["confirmation_id"])))
        row.expires_at = dt.datetime.now(dt.UTC).replace(tzinfo=None) - dt.timedelta(minutes=1)
        db.commit()
    r_expired = client.post(
        "/api/orders/confirm", params={"confirmation_id": conf["confirmation_id"]}, headers=_headers(token_a),
    )
    assert r_expired.status_code == 409

    # Fresh confirmation, place once, then reuse must be rejected.
    conf2 = client.post("/api/orders/preview", headers=_headers(token_a)).json()
    r1 = client.post(
        "/api/orders/confirm", params={"confirmation_id": conf2["confirmation_id"]}, headers=_headers(token_a),
    )
    assert r1.status_code == 200
    r2 = client.post(
        "/api/orders/confirm", params={"confirmation_id": conf2["confirmation_id"]}, headers=_headers(token_a),
    )
    assert r2.status_code == 409


def test_rest_cart_version_change_invalidates_confirmation(client):
    token = _token(client)
    headers = _headers(token)
    client.post("/api/cart/item", json={"dish_id": SAFE_DISH, "quantity": 1}, headers=headers)
    conf = client.post("/api/orders/preview", headers=headers).json()
    client.post("/api/cart/item", json={"dish_id": SAFE_DISH, "quantity": 1, "operation": "set"}, headers=headers)
    r = client.post("/api/orders/confirm", params={"confirmation_id": conf["confirmation_id"]}, headers=headers)
    assert r.status_code == 409


def test_rest_price_change_after_preview_rejected(client):
    token = _token(client)
    headers = _headers(token)
    client.post("/api/cart/item", json={"dish_id": SAFE_DISH, "quantity": 1}, headers=headers)
    conf = client.post("/api/orders/preview", headers=headers).json()
    with SessionLocal() as db:
        dish = db.get(Dish, SAFE_DISH)
        dish.price += 50
        db.commit()
    try:
        r = client.post("/api/orders/confirm", params={"confirmation_id": conf["confirmation_id"]}, headers=headers)
        assert r.status_code == 409
    finally:
        with SessionLocal() as db:
            dish = db.get(Dish, SAFE_DISH)
            dish.price -= 50
            db.commit()


def test_rest_restaurant_closes_after_preview_rejected(client):
    token = _token(client)
    headers = _headers(token)
    client.post("/api/cart/item", json={"dish_id": SAFE_DISH, "quantity": 1}, headers=headers)
    conf = client.post("/api/orders/preview", headers=headers).json()
    with SessionLocal() as db:
        rest = db.get(Restaurant, "R001")
        rest.is_open = False
        db.commit()
    try:
        r = client.post("/api/orders/confirm", params={"confirmation_id": conf["confirmation_id"]}, headers=headers)
        assert r.status_code == 409
    finally:
        with SessionLocal() as db:
            rest = db.get(Restaurant, "R001")
            rest.is_open = True
            db.commit()


def test_rest_high_value_order_needs_explicit_ack(client):
    token = _token(client)
    headers = _headers(token)
    client.post("/api/cart/item", json={"dish_id": SAFE_DISH, "quantity": 6, "operation": "set"}, headers=headers)  # Rs 2058
    conf = client.post("/api/orders/preview", headers=headers).json()
    assert conf["requires_high_value_ack"] is True

    r_no_ack = client.post("/api/orders/confirm", params={"confirmation_id": conf["confirmation_id"]}, headers=headers)
    assert r_no_ack.status_code == 409

    r_ack = client.post(
        "/api/orders/confirm",
        params={"confirmation_id": conf["confirmation_id"], "acknowledge_high_value": True},
        headers=headers,
    )
    assert r_ack.status_code == 200


def test_rest_sequential_double_confirm_gives_exactly_one_order(client):
    """Two confirm attempts for the same confirmation id, back to back: the
    first succeeds, the second is rejected as already-used. This is the
    duplicate-order-prevention guarantee stated at the service layer in
    test_cart_orders.py::test_reuse_same_confirmation_rejected and
    ::test_two_confirmations_same_cart_gives_exactly_one_order; re-driven here
    through REST to confirm the adapter doesn't weaken it.

    True simultaneous-thread concurrency was tried here and deliberately
    removed: this test DB's conftest.py uses SQLAlchemy's StaticPool, which
    hands every session the *same single* underlying SQLite connection, so
    real parallel threads corrupt each other at the harness level (not a
    production bug) instead of exercising row locks the way separate Postgres
    connections would. services/orders.py's "lock cart row then confirmation
    row" (SELECT ... FOR UPDATE, see place_order) is a structural guarantee
    that only a real multi-connection Postgres test (or a live staging
    deployment) can soundly verify under genuine concurrency -- flagged here
    as implemented-not-independently-verified-under-load rather than
    fabricating a pass against an unsound harness."""
    token = _token(client)
    headers = _headers(token)
    client.post("/api/cart/item", json={"dish_id": SAFE_DISH, "quantity": 1}, headers=headers)
    conf = client.post("/api/orders/preview", headers=headers).json()

    r1 = client.post("/api/orders/confirm", params={"confirmation_id": conf["confirmation_id"]}, headers=headers)
    r2 = client.post("/api/orders/confirm", params={"confirmation_id": conf["confirmation_id"]}, headers=headers)
    assert r1.status_code == 200
    assert r2.status_code == 409


def test_rest_per_user_isolation_on_track_and_cancel(client):
    token_a = _token(client)
    token_b = _token(client)
    client.post("/api/cart/item", json={"dish_id": SAFE_DISH, "quantity": 1}, headers=_headers(token_a))
    conf = client.post("/api/orders/preview", headers=_headers(token_a)).json()
    order = client.post(
        "/api/orders/confirm", params={"confirmation_id": conf["confirmation_id"]}, headers=_headers(token_a),
    ).json()
    order_id = order["order_id"]

    r_track_other = client.get("/api/orders/track", params={"order_id": order_id}, headers=_headers(token_b))
    assert r_track_other.status_code == 404

    r_cancel_other = client.post(f"/api/orders/{order_id}/cancel", headers=_headers(token_b))
    assert r_cancel_other.status_code == 409

    r_track_owner = client.get("/api/orders/track", params={"order_id": order_id}, headers=_headers(token_a))
    assert r_track_owner.status_code == 200
