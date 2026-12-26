"""Group orders: a host shares a link, friends join and add their own items,
host finalizes into their own Cart. All the real safety logic is borrowed
from services/constraints.py and mirrors services/cart.py's tighten-only rule
(CLAUDE.md #4) -- a participant's diet/allergens can only ever tighten the
group's merged constraint, never loosen it, exactly like a single Cart.

Not an MCP tool: CLAUDE.md #2 fixes the 8 MCP tools, and a shared link is
inherently a web flow a non-chat friend can use, so this is REST+frontend only."""
import secrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.db import utcnow
from ..core.errors import ServiceError
from ..models import CartItem, Dish, GroupOrder, GroupOrderItem, Restaurant, User
from . import constraints as C
from .audit import write_audit
from .cart import get_or_create_cart, view_cart
from .orders import _hash

GROUP_ORDER_TTL_MIN = 180  # 3 hours to gather a group's order


def _get_group(db: Session, token: str, *, for_update: bool = False):
    stmt = select(GroupOrder).where(GroupOrder.token_hash == _hash(token))
    if for_update:
        stmt = stmt.with_for_update()
    group = db.scalar(stmt)
    if not group:
        raise ServiceError("GROUP_ORDER_NOT_FOUND", "no such group order")
    return group


def create_group_order(db: Session, host: User, restaurant_id: str) -> dict:
    rest = db.get(Restaurant, restaurant_id)
    if not rest:
        raise ServiceError("RESTAURANT_NOT_FOUND", f"unknown restaurant {restaurant_id}")
    if not C.restaurant_open(rest):
        raise ServiceError("RESTAURANT_CLOSED", f"{rest.id} is closed")
    token = secrets.token_urlsafe(16)
    group = GroupOrder(token_hash=_hash(token), host_user_id=host.id, restaurant_id=rest.id,
                        required_diet=C.norm_diet(host.diet), extra_allergens=sorted(set(host.allergens or [])),
                        expires_at=utcnow() + timedelta(minutes=GROUP_ORDER_TTL_MIN))
    db.add(group)
    db.commit()
    return {"token": token, "restaurant_id": rest.id, "restaurant_name": rest.name,
            "expires_at": group.expires_at.isoformat() + "Z"}


def _constraints(group: GroupOrder) -> C.Constraints:
    return C.Constraints(group.required_diet or "nonveg", frozenset(group.extra_allergens or []))


def view_group_order(db: Session, user: User, token: str) -> dict:
    group = _get_group(db, token)
    rest = db.get(Restaurant, group.restaurant_id)
    dishes = {d.id: d for d in db.scalars(select(Dish).where(Dish.id.in_([i.dish_id for i in group.items])))}
    items = [{"item_id": i.id, "dish_id": i.dish_id, "name": dishes[i.dish_id].name, "quantity": i.quantity,
              "unit_price": dishes[i.dish_id].price, "subtotal": dishes[i.dish_id].price * i.quantity,
              "added_by": i.user_name, "user_id": i.user_id} for i in group.items]
    return {"token": token, "status": group.status, "restaurant_id": rest.id, "restaurant_name": rest.name,
            "is_host": user.id == group.host_user_id, "host_user_id": group.host_user_id,
            "required_diet": group.required_diet, "extra_allergens": group.extra_allergens,
            "items": items, "total": sum(i["subtotal"] for i in items),
            "expires_at": group.expires_at.isoformat() + "Z"}


def add_item(db: Session, user: User, token: str, dish_id: str, quantity: int = 1) -> dict:
    if not isinstance(quantity, int) or isinstance(quantity, bool) or not (1 <= quantity <= 20):
        raise ServiceError("BAD_QUANTITY", "quantity must be 1..20")
    group = _get_group(db, token, for_update=True)
    if group.status != "open":
        raise ServiceError("GROUP_ORDER_CLOSED", f"group order is {group.status}")
    if group.expires_at < utcnow():
        raise ServiceError("GROUP_ORDER_EXPIRED", "group order has expired")
    dish = db.get(Dish, dish_id)
    if not dish or dish.restaurant_id != group.restaurant_id:
        raise ServiceError("DISH_NOT_FOUND", f"{dish_id} is not on this group order's menu")

    # Tighten-only: fold this participant's own diet/allergens into the group's
    # merged constraint, same rule as a single Cart (CLAUDE.md #4).
    new_diet = C.stricter_diet(group.required_diet, C.norm_diet(user.diet))
    new_allergens = sorted(set(group.extra_allergens or []) | {C.norm_allergen(a) for a in (user.allergens or [])})
    merged = C.Constraints(new_diet or "nonveg", frozenset(new_allergens))

    v = C.dish_violations(dish, merged)
    if v:
        write_audit(user.id, "group_order_add_item", "reject", v[0], {"dish_id": dish_id, "token_prefix": token[:6]})
        raise ServiceError(v[0].split(":")[0], f"{dish_id} violates {v[0]}")

    existing_dishes = {d.id: d for d in db.scalars(select(Dish).where(Dish.id.in_({i.dish_id for i in group.items})))}
    for it in group.items:
        ev = C.dish_violations(existing_dishes[it.dish_id], merged)
        if ev:
            write_audit(user.id, "group_order_add_item", "reject", "GROUP_CONSTRAINT_CONFLICT",
                        {"conflicting_item": it.dish_id, "token_prefix": token[:6]})
            raise ServiceError("GROUP_CONSTRAINT_CONFLICT",
                                f"your restriction conflicts with {it.dish_id}, already added by {it.user_name or 'another participant'} "
                                f"-- ask them to remove it before you join")

    group.required_diet, group.extra_allergens = new_diet, new_allergens
    row = next((i for i in group.items if i.user_id == user.id and i.dish_id == dish_id), None)
    if row:
        row.quantity += quantity
    else:
        group.items.append(GroupOrderItem(group_order_id=group.id, user_id=user.id,
                                           user_name=user.name or user.email, dish_id=dish_id, quantity=quantity))
    db.commit()
    return view_group_order(db, user, token)


def remove_item(db: Session, user: User, token: str, item_id: str) -> dict:
    group = _get_group(db, token, for_update=True)
    if group.status != "open":
        raise ServiceError("GROUP_ORDER_CLOSED", f"group order is {group.status}")
    item = next((i for i in group.items if i.id == item_id), None)
    if not item:
        raise ServiceError("ITEM_NOT_IN_GROUP_ORDER", f"{item_id} not in this group order")
    if item.user_id != user.id and user.id != group.host_user_id:
        raise ServiceError("NOT_YOUR_ITEM", "only the person who added this item, or the host, can remove it")
    group.items.remove(item)
    db.commit()
    return view_group_order(db, user, token)


def cancel_group_order(db: Session, user: User, token: str) -> dict:
    group = _get_group(db, token, for_update=True)
    if user.id != group.host_user_id:
        raise ServiceError("NOT_HOST", "only the host can cancel a group order")
    group.status = "cancelled"
    db.commit()
    return {"token": token, "status": group.status}


def finalize_group_order(db: Session, host: User, token: str) -> dict:
    """Merges the group's items into the host's own (must be empty) Cart,
    copying over the group's already-tightened diet/allergen constraints, then
    leaves checkout to the NORMAL preview_order/place_order flow -- no change
    to that transaction at all (CLAUDE.md #3 stays exactly as it was)."""
    group = _get_group(db, token, for_update=True)
    if host.id != group.host_user_id:
        raise ServiceError("NOT_HOST", "only the host can finalize a group order")
    if group.status != "open":
        raise ServiceError("GROUP_ORDER_CLOSED", f"group order is {group.status}")
    if not group.items:
        raise ServiceError("GROUP_ORDER_EMPTY", "group order has no items")
    rest = db.get(Restaurant, group.restaurant_id)
    if not C.restaurant_open(rest):
        raise ServiceError("RESTAURANT_CLOSED", f"{rest.id} is closed")

    cart = get_or_create_cart(db, host)
    if cart.items:
        raise ServiceError("CART_NOT_EMPTY", "clear your own cart before finalizing a group order into it")

    merged = _constraints(group)
    totals: dict[str, int] = {}
    for it in group.items:
        totals[it.dish_id] = totals.get(it.dish_id, 0) + it.quantity
    dishes = {d.id: d for d in db.scalars(select(Dish).where(Dish.id.in_(totals)))}
    for dish_id, qty in totals.items():
        v = C.dish_violations(dishes[dish_id], merged)
        if v:
            write_audit(host.id, "group_order_finalize", "reject", v[0], {"dish_id": dish_id})
            raise ServiceError(v[0].split(":")[0], f"{dish_id} violates {v[0]}")

    cart.restaurant_id = rest.id
    cart.required_diet = C.stricter_diet(cart.required_diet, merged.diet)
    cart.extra_allergens = sorted(set(cart.extra_allergens or []) | merged.allergens)
    for dish_id, qty in totals.items():
        cart.items.append(CartItem(dish_id=dish_id, quantity=qty))
    cart.version += 1
    group.status = "locked"
    db.commit()
    return view_cart(db, host)
