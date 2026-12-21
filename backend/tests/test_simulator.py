import time
import types

from conftest import make_user

from app.models import Order
from app.services.cart import add_to_cart
from app.services.orders import place_order, preview_order
from app.simulator import engine

SAFE_DISH = "D0001"


def test_full_lifecycle_advances_with_high_sim_speed(db, monkeypatch):
    monkeypatch.setattr(engine, "settings", types.SimpleNamespace(sim_speed=1_000_000.0))
    u = make_user(db, city="Bengaluru")
    add_to_cart(db, u, dish_id=SAFE_DISH, quantity=1)
    conf = preview_order(db, u)
    order_id = place_order(db, u, conf["confirmation_id"])["order_id"]

    for _ in range(len(engine.STAGE_FLOW) - 1):
        time.sleep(0.01)
        engine.advance_due_orders(db)

    order = db.get(Order, order_id)
    assert order.status == "DELIVERED"
    assert order.delivered_at is not None
