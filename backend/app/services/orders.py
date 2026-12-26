"""preview/place/track/cancel. place_order is the one transaction that must be
concurrency-safe: lock cart row then confirmation row (fixed order), re-validate everything."""
import hashlib
import secrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.db import utcnow
from ..core.errors import ServiceError
from ..models import Cart, Confirmation, Dish, Order, OrderEvent, OrderItem, Restaurant, User
from . import constraints as C
from .audit import write_audit
from .cart import add_to_cart, clear_cart, view_cart
from .search import user_location
from ..simulator.engine import schedule_next

CANCELLABLE_STATUSES = {"PLACED", "ACCEPTED", "PREPARING"}
CONFIRMATION_TTL_MIN = 10


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _payload_hash(cart: Cart, total: int) -> str:
    items = sorted((i.dish_id, i.quantity) for i in cart.items)
    return hashlib.sha256(f"{cart.id}:{cart.version}:{items}:{total}".encode()).hexdigest()


def _revalidate(db: Session, user: User, cart: Cart) -> tuple[Restaurant, int, int]:
    """Re-check open status, city, diet, allergens, budget, ETA. Returns
    (restaurant, total, eta_min). Raises ServiceError with a SPEC-section-6
    reason code on any violation."""
    rest = db.get(Restaurant, cart.restaurant_id)
    if not rest or not C.restaurant_open(rest):
        raise ServiceError("RESTAURANT_CLOSED", "restaurant is closed")
    if rest.city != user.city:
        raise ServiceError("WRONG_CITY", f"{rest.id} is not in your city ({user.city})")
    c = C.effective(user, cart)
    dishes = {d.id: d for d in db.scalars(select(Dish).where(Dish.id.in_([i.dish_id for i in cart.items])))}
    total = 0
    for it in cart.items:
        d = dishes[it.dish_id]
        v = C.dish_violations(d, C.Constraints(c.diet, c.allergens))
        if v:
            raise ServiceError(v[0].split(":")[0], f"{d.id} violates {v[0]}")
        total += d.price * it.quantity
    if c.max_total is not None and total > c.max_total:
        raise ServiceError("BUDGET", f"total {total} exceeds budget {c.max_total}")
    lat, lng = user_location(db, user)
    eta = C.eta_minutes([dishes[it.dish_id].prep_minutes for it in cart.items], C.travel_minutes(lat, lng, rest))
    if c.max_eta_min is not None and eta > c.max_eta_min:
        raise ServiceError("ETA", f"eta {eta} exceeds requested {c.max_eta_min} minutes")
    return rest, total, eta


def preview_order(db: Session, user: User) -> dict:
    cart = db.scalar(select(Cart).where(Cart.user_id == user.id, Cart.status == "open"))
    if not cart or not cart.items:
        raise ServiceError("CART_EMPTY", "cart has no items")
    try:
        _rest, total, eta = _revalidate(db, user, cart)
    except ServiceError as e:
        write_audit(user.id, "preview_order", "reject", e.code, {"cart_id": cart.id})
        raise
    token = secrets.token_urlsafe(32)
    conf = Confirmation(token_hash=_hash(token), user_id=user.id, cart_id=cart.id, cart_version=cart.version,
                        payload_hash=_payload_hash(cart, total), total=total, eta_min=eta or 0,
                        requires_high_value_ack=total > settings.high_value_threshold_inr,
                        expires_at=utcnow() + timedelta(minutes=CONFIRMATION_TTL_MIN))
    db.add(conf)
    db.commit()
    # The DB column stays a naive UTC datetime (CLAUDE.md convention); format as
    # an explicit UTC ISO string only here, at the output boundary both REST and
    # MCP share, so neither adapter has to know or duplicate that it's UTC.
    return {"confirmation_id": token, "expires_at": conf.expires_at.isoformat() + "Z", "total": total,
            "eta_min": eta, "requires_high_value_ack": conf.requires_high_value_ack}


def place_order(db: Session, user: User, confirmation_id: str, acknowledge_high_value: bool = False) -> dict:
    peek = db.scalar(select(Confirmation).where(Confirmation.token_hash == _hash(confirmation_id)))
    if not peek:
        write_audit(user.id, "place_order", "reject", "CONF_INVALID")
        raise ServiceError("CONF_INVALID", "unknown confirmation id")
    if peek.user_id != user.id:
        write_audit(user.id, "place_order", "reject", "CONF_WRONG_USER")
        raise ServiceError("CONF_WRONG_USER", "confirmation belongs to another user")

    cart = db.execute(select(Cart).where(Cart.id == peek.cart_id).with_for_update()).scalar_one()
    conf = db.execute(select(Confirmation).where(Confirmation.id == peek.id).with_for_update()).scalar_one()

    def reject(code: str, msg: str):
        db.rollback()
        write_audit(user.id, "place_order", "reject", code, {"cart_id": cart.id})
        raise ServiceError(code, msg)

    if conf.used_at is not None:
        reject("CONF_USED", "confirmation already used")
    if conf.expires_at < utcnow():
        reject("CONF_EXPIRED", "confirmation expired")
    if cart.status != "open":
        reject("CONF_STALE_CART", "cart is no longer open")
    if conf.cart_version != cart.version:
        reject("CONF_STALE_CART", "cart changed since preview")
    if conf.payload_hash != _payload_hash(cart, conf.total):
        reject("CONF_INVALID", "payload mismatch")

    try:
        rest, total, _eta = _revalidate(db, user, cart)
    except ServiceError as e:
        reject(e.code, e.message)
    if total != conf.total:
        # A dish price can change between preview and placement without the
        # cart itself changing (no version bump) -- never silently charge a
        # different amount than what was previewed and confirmed.
        reject("PRICE_CHANGED", f"total is now {total}, was {conf.total} at preview -- get a new preview")
    if conf.requires_high_value_ack and not acknowledge_high_value:
        reject("HIGH_VALUE_NO_ACK", "order total requires explicit high-value acknowledgement")

    dishes = {d.id: d for d in db.scalars(select(Dish).where(Dish.id.in_([i.dish_id for i in cart.items])))}
    order = Order(user_id=user.id, restaurant_id=rest.id, cart_id=cart.id, confirmation_id=conf.id,
                  status="PLACED", total=conf.total, eta_min=conf.eta_min)
    for it in cart.items:
        d = dishes[it.dish_id]
        order.items.append(OrderItem(dish_id=d.id, name=d.name, quantity=it.quantity, unit_price=d.price))
    schedule_next(order)
    db.add(order)
    db.flush()
    db.add(OrderEvent(order_id=order.id, status="PLACED"))
    conf.used_at = utcnow()
    cart.status = "ordered"
    db.commit()
    return {"order_id": order.id, "status": order.status, "total": order.total, "eta_min": order.eta_min}


def track_order(db: Session, user: User, order_id: str | None = None) -> dict:
    if order_id:
        order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id))
    else:
        order = db.scalar(select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc()))
    if not order:
        raise ServiceError("ORDER_NOT_FOUND", "no such order")
    events = db.scalars(select(OrderEvent).where(OrderEvent.order_id == order.id).order_by(OrderEvent.at)).all()
    return {"order_id": order.id, "status": order.status, "total": order.total, "eta_min": order.eta_min,
            "placed_at": order.placed_at, "history": [{"status": e.status, "at": e.at} for e in events]}


def cancel_order(db: Session, user: User, order_id: str) -> dict:
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id))
    if not order:
        raise ServiceError("ORDER_NOT_FOUND", "no such order")
    if order.status not in CANCELLABLE_STATUSES:
        write_audit(user.id, "cancel_order", "reject", "NOT_CANCELLABLE", {"order_id": order_id})
        raise ServiceError("NOT_CANCELLABLE", f"cannot cancel order in status {order.status}")
    order.status = "CANCELLED"
    db.add(OrderEvent(order_id=order.id, status="CANCELLED"))
    db.commit()
    return {"order_id": order.id, "status": order.status}


def list_orders(db: Session, user: User, limit: int = 20) -> dict:
    orders = db.scalars(select(Order).where(Order.user_id == user.id)
                        .order_by(Order.placed_at.desc()).limit(limit)).all()
    return {"orders": [
        {"order_id": o.id, "restaurant_id": o.restaurant_id, "status": o.status, "total": o.total,
         "placed_at": o.placed_at,
         "items": [{"dish_id": it.dish_id, "name": it.name, "quantity": it.quantity} for it in o.items]}
        for o in orders
    ]}


def preferences(db: Session, user: User) -> dict:
    """Derived purely from the user's OWN past orders -- never invented, never
    shared across users. Informational/ranking only (e.g. a frontend "reorder
    your usual" suggestion): a repeat dish still goes through the exact same
    add_to_cart validation as a brand-new one, so this can never silently
    relax a diet/allergen/budget constraint (CLAUDE.md #4)."""
    orders = db.scalars(select(Order).where(Order.user_id == user.id)).all()
    dish_counts: dict[str, dict] = {}
    restaurant_counts: dict[str, int] = {}
    for o in orders:
        restaurant_counts[o.restaurant_id] = restaurant_counts.get(o.restaurant_id, 0) + 1
        for it in o.items:
            entry = dish_counts.setdefault(it.dish_id, {"dish_id": it.dish_id, "name": it.name, "count": 0})
            entry["count"] += it.quantity
    top_dishes = sorted(dish_counts.values(), key=lambda d: -d["count"])[:5]
    favorite_restaurant_id = max(restaurant_counts, key=restaurant_counts.get) if restaurant_counts else None
    return {"order_count": len(orders), "top_dishes": top_dishes, "favorite_restaurant_id": favorite_restaurant_id}


def reorder(db: Session, user: User, order_id: str) -> dict:
    """Re-adds a past order's items to a FRESH cart, one at a time, through the
    normal add_to_cart() path -- every diet/allergen/budget/open/city check
    re-runs exactly as it would for a brand-new order (a dish that's since
    become unavailable, or a restaurant that's since closed, is reported in
    `skipped`, not silently included). Never places anything itself: the
    user/agent still needs preview_order + an explicit confirmation afterwards,
    same as any other cart (CLAUDE.md #8) -- reorder only fills the cart."""
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id))
    if not order:
        raise ServiceError("ORDER_NOT_FOUND", "no such order")
    clear_cart(db, user)  # start from empty so reorder is deterministic, not additive to whatever was there
    added, skipped = [], []
    for it in order.items:
        try:
            add_to_cart(db, user, dish_id=it.dish_id, quantity=it.quantity, operation="add")
            added.append(it.dish_id)
        except ServiceError as e:
            skipped.append({"dish_id": it.dish_id, "name": it.name, "reason": e.code})
    return {"cart": view_cart(db, user), "added": added, "skipped": skipped}
