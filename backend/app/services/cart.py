"""Cart mutations: add/set/remove/swap. The ONLY place cart state changes.
Request constraints persist on the cart (tighten-only for diet/allergens);
single restaurant per cart; every mutation bumps version."""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.errors import ServiceError
from ..models import Cart, CartItem, Dish, Restaurant, User
from . import constraints as C
from .audit import write_audit
from .search import user_location

VALID_OPS = {"add", "set", "remove", "swap"}


def get_or_create_cart(db: Session, user: User) -> Cart:
    # Locks the row (on Postgres; a harmless no-op under SQLite's own
    # whole-database write lock) so two concurrent add_to_cart calls for the
    # same user can't both read the same version and silently lose an update.
    cart = db.scalar(select(Cart).where(Cart.user_id == user.id, Cart.status == "open").with_for_update())
    if cart:
        return cart
    cart = Cart(user_id=user.id)
    db.add(cart)
    try:
        db.flush()
    except IntegrityError:
        # ix_one_open_cart_unique caught a concurrent create for this user.
        db.rollback()
        cart = db.scalar(select(Cart).where(Cart.user_id == user.id, Cart.status == "open").with_for_update())
    return cart


def _check_qty(q: int) -> None:
    if not isinstance(q, int) or isinstance(q, bool) or not (1 <= q <= 20):
        raise ServiceError("BAD_QUANTITY", "quantity must be 1..20")


def _persist_constraints(cart: Cart, request_diet, request_allergens, request_max_total, request_max_eta) -> None:
    if request_diet:
        cart.required_diet = C.stricter_diet(cart.required_diet, C.norm_diet(request_diet))
    if request_allergens:
        cart.extra_allergens = sorted(set(cart.extra_allergens or []) | {C.norm_allergen(a) for a in request_allergens})
    if request_max_total is not None:
        cart.max_total = request_max_total
    if request_max_eta is not None:
        cart.max_eta_min = request_max_eta


def add_to_cart(db: Session, user: User, *, dish_id: str, quantity: int = 1, operation: str = "add",
                 replace_dish_id: str | None = None, request_diet: str | None = None,
                 request_allergens=(), request_max_total: int | None = None,
                 request_max_eta: int | None = None) -> dict:
    if operation not in VALID_OPS:
        raise ServiceError("BAD_OPERATION", f"operation must be one of {sorted(VALID_OPS)}")
    if request_allergens:
        request_allergens = C.validate_allergens(request_allergens)
    cart = get_or_create_cart(db, user)
    _persist_constraints(cart, request_diet, request_allergens, request_max_total, request_max_eta)

    items = {it.dish_id: it.quantity for it in cart.items}  # hypothetical next state

    if operation == "remove":
        if dish_id not in items:
            raise ServiceError("ITEM_NOT_IN_CART", f"{dish_id} not in cart")
        del items[dish_id]
    elif operation == "swap":
        if not replace_dish_id:
            raise ServiceError("BAD_OPERATION", "swap requires replace_dish_id")
        if replace_dish_id not in items:
            raise ServiceError("ITEM_NOT_IN_CART", f"{replace_dish_id} not in cart")
        final_qty = quantity if quantity else items[replace_dish_id]
        _check_qty(final_qty)
        del items[replace_dish_id]
        items[dish_id] = final_qty
    else:  # add | set
        final_qty = items.get(dish_id, 0) + quantity if operation == "add" else quantity
        _check_qty(final_qty)
        items[dish_id] = final_qty

    if not items:
        _apply(db, cart, {})
        db.commit()
        return view_cart(db, user)

    dishes = {d.id: d for d in db.scalars(select(Dish).where(Dish.id.in_(items)))}
    missing = set(items) - dishes.keys()
    if missing:
        raise ServiceError("DISH_NOT_FOUND", f"unknown dish(es): {sorted(missing)}")

    rest_ids = {d.restaurant_id for d in dishes.values()}
    if len(rest_ids) > 1:
        raise ServiceError("CART_RESTAURANT_MISMATCH", "cart items must share one restaurant")
    rest = db.get(Restaurant, next(iter(rest_ids)))
    if not C.restaurant_open(rest):
        raise ServiceError("RESTAURANT_CLOSED", f"{rest.id} is closed")
    if rest.city != user.city:
        write_audit(user.id, "add_to_cart", "reject", "WRONG_CITY", {"dish_id": dish_id})
        raise ServiceError("WRONG_CITY", f"{rest.id} is not in your city ({user.city})")

    c = C.effective(user, cart)
    total = 0
    for did, qty in items.items():
        d = dishes[did]
        v = C.dish_violations(d, C.Constraints(c.diet, c.allergens))
        if v:
            write_audit(user.id, "add_to_cart", "reject", v[0], {"dish_id": did})
            raise ServiceError(v[0].split(":")[0], f"{did} violates {v[0]}")
        total += d.price * qty
    if c.max_total is not None and total > c.max_total:
        write_audit(user.id, "add_to_cart", "reject", "BUDGET", {"dish_id": dish_id})
        raise ServiceError("BUDGET", f"cart total {total} exceeds budget {c.max_total}")
    if c.max_eta_min is not None:
        lat, lng = user_location(db, user)
        eta = C.eta_minutes([dishes[did].prep_minutes for did in items], C.travel_minutes(lat, lng, rest))
        if eta > c.max_eta_min:
            write_audit(user.id, "add_to_cart", "reject", "ETA", {"dish_id": dish_id})
            raise ServiceError("ETA", f"eta {eta} exceeds requested {c.max_eta_min} minutes")

    _apply(db, cart, items)
    cart.restaurant_id = rest.id
    cart.version += 1
    db.commit()
    return view_cart(db, user)


def _apply(db: Session, cart: Cart, items: dict[str, int]) -> None:
    existing = {it.dish_id: it for it in cart.items}
    for did, it in existing.items():
        if did not in items:
            cart.items.remove(it)
    for did, qty in items.items():
        if did in existing:
            existing[did].quantity = qty
        else:
            cart.items.append(CartItem(dish_id=did, quantity=qty))
    if not items:
        cart.restaurant_id = None
        cart.version += 1


def view_cart(db: Session, user: User) -> dict:
    cart = db.scalar(select(Cart).where(Cart.user_id == user.id, Cart.status == "open"))
    if not cart or not cart.items:
        return {"cart_id": cart.id if cart else None, "items": [], "total": 0,
                "version": cart.version if cart else 0,
                "restaurant_id": cart.restaurant_id if cart else None, "restaurant_name": None,
                "eta_min": None,
                "max_total": cart.max_total if cart else None,
                "max_eta_min": cart.max_eta_min if cart else None}
    dishes = {d.id: d for d in db.scalars(select(Dish).where(Dish.id.in_([i.dish_id for i in cart.items])))}
    rest = db.get(Restaurant, cart.restaurant_id)
    lat, lng = user_location(db, user)
    travel = C.travel_minutes(lat, lng, rest) if rest else 0
    items_out, total, preps = [], 0, []
    for it in cart.items:
        d = dishes[it.dish_id]
        items_out.append({"dish_id": d.id, "name": d.name, "quantity": it.quantity,
                          "unit_price": d.price, "subtotal": d.price * it.quantity})
        total += d.price * it.quantity
        preps.append(d.prep_minutes)
    eta = C.eta_minutes(preps, travel) if rest else None
    return {"cart_id": cart.id, "items": items_out, "total": total, "version": cart.version,
            "restaurant_id": cart.restaurant_id, "restaurant_name": rest.name if rest else None,
            "eta_min": eta,
            # The request-specific constraint actually in force for this cart (CLAUDE.md
            # #4: tighten-only) -- distinct from the user's own profile default, which the
            # frontend already has from `user.budget`. Without this, the UI had no way to
            # tell "a request this round asked for a tighter budget than the profile" from
            # "no request constraint was ever given" (section 2.6 of the Dec 2026 audit).
            "max_total": cart.max_total, "max_eta_min": cart.max_eta_min}


def clear_cart(db: Session, user: User) -> dict:
    """Removes every item from the user's open cart, one at a time through the
    SAME add_to_cart(operation="remove") used by a normal chat message -- no
    separate "clear" business rule to keep in sync with it. Composition only;
    not a new MCP tool (CLAUDE.md #2: exactly 8), so it's REST-only, for the
    cart panel's "Clear cart" button."""
    cart = get_or_create_cart(db, user)
    for dish_id in [it.dish_id for it in cart.items]:
        add_to_cart(db, user, dish_id=dish_id, quantity=0, operation="remove")
    return view_cart(db, user)
