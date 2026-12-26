import pytest
from conftest import make_user

from app.core.errors import ServiceError
from app.services.cart import add_to_cart
from app.services.group_orders import (add_item, cancel_group_order, create_group_order,
                                        finalize_group_order, remove_item, view_group_order)
from app.services.orders import place_order, preview_order

VEG_DISH = "D0001"      # R001, veg, no allergens
NONVEG_DISH = "D0002"   # R001, nonveg
PEANUT_DISH = "D0010"   # R001, veg but contains peanut


def test_create_join_add_finalize_then_checkout(db):
    host = make_user(db, city="Bengaluru")
    friend = make_user(db, city="Bengaluru", diet="veg")
    group = create_group_order(db, host, "R001")
    token = group["token"]

    view = view_group_order(db, friend, token)
    assert view["is_host"] is False
    assert view["items"] == []

    add_item(db, friend, token, VEG_DISH, 2)
    out = view_group_order(db, host, token)
    assert out["is_host"] is True
    assert out["items"][0]["dish_id"] == VEG_DISH
    assert out["items"][0]["quantity"] == 2
    assert out["required_diet"] == "veg"  # tightened by the friend's own diet

    finalized_cart = finalize_group_order(db, host, token)
    assert finalized_cart["restaurant_id"] == "R001"
    assert any(i["dish_id"] == VEG_DISH and i["quantity"] == 2 for i in finalized_cart["items"])

    conf = preview_order(db, host)
    order = place_order(db, host, conf["confirmation_id"])
    assert order["status"] == "PLACED"


def test_allergen_rejected_at_add_item(db):
    host = make_user(db, city="Bengaluru")
    friend = make_user(db, city="Bengaluru", allergens=["peanut"])
    token = create_group_order(db, host, "R001")["token"]
    with pytest.raises(ServiceError) as e:
        add_item(db, friend, token, PEANUT_DISH, 1)
    assert e.value.code == "ALLERGEN"


def test_tighten_only_blocks_new_join_conflicting_with_existing_item(db):
    host = make_user(db, city="Bengaluru")
    nonveg_friend = make_user(db, city="Bengaluru")
    veg_friend = make_user(db, city="Bengaluru", diet="veg")
    token = create_group_order(db, host, "R001")["token"]

    add_item(db, nonveg_friend, token, NONVEG_DISH, 1)  # fine, group diet still nonveg

    with pytest.raises(ServiceError) as e:
        add_item(db, veg_friend, token, VEG_DISH, 1)
    assert e.value.code == "GROUP_CONSTRAINT_CONFLICT"


def test_remove_item_permissions(db):
    host = make_user(db, city="Bengaluru")
    friend = make_user(db, city="Bengaluru")
    other = make_user(db, city="Bengaluru")
    token = create_group_order(db, host, "R001")["token"]
    out = add_item(db, friend, token, VEG_DISH, 1)
    item_id = out["items"][0]["item_id"]

    with pytest.raises(ServiceError) as e:
        remove_item(db, other, token, item_id)
    assert e.value.code == "NOT_YOUR_ITEM"

    out = remove_item(db, host, token, item_id)  # host can remove anyone's item
    assert out["items"] == []


def test_finalize_requires_empty_host_cart(db):
    host = make_user(db, city="Bengaluru")
    friend = make_user(db, city="Bengaluru")
    add_to_cart(db, host, dish_id=VEG_DISH, quantity=1)
    token = create_group_order(db, host, "R001")["token"]
    add_item(db, friend, token, VEG_DISH, 1)
    with pytest.raises(ServiceError) as e:
        finalize_group_order(db, host, token)
    assert e.value.code == "CART_NOT_EMPTY"


def test_only_host_can_finalize_or_cancel(db):
    host = make_user(db, city="Bengaluru")
    friend = make_user(db, city="Bengaluru")
    token = create_group_order(db, host, "R001")["token"]
    add_item(db, friend, token, VEG_DISH, 1)

    with pytest.raises(ServiceError) as e:
        finalize_group_order(db, friend, token)
    assert e.value.code == "NOT_HOST"

    with pytest.raises(ServiceError) as e:
        cancel_group_order(db, friend, token)
    assert e.value.code == "NOT_HOST"

    out = cancel_group_order(db, host, token)
    assert out["status"] == "cancelled"
    with pytest.raises(ServiceError) as e:
        add_item(db, friend, token, VEG_DISH, 1)
    assert e.value.code == "GROUP_ORDER_CLOSED"


def test_unknown_token_not_found(db):
    host = make_user(db, city="Bengaluru")
    with pytest.raises(ServiceError) as e:
        view_group_order(db, host, "not-a-real-token")
    assert e.value.code == "GROUP_ORDER_NOT_FOUND"
