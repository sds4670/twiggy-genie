import uuid
from datetime import datetime

from sqlalchemy import (JSON, CheckConstraint, DateTime, Float, ForeignKey, Index,
                        Integer, String, UniqueConstraint, text)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .core.db import Base, utcnow


def new_id() -> str:
    return uuid.uuid4().hex


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String, unique=True)
    password_hash: Mapped[str | None] = mapped_column(String, nullable=True)  # None = eval user
    name: Mapped[str] = mapped_column(String, default="")
    address: Mapped[str] = mapped_column(String, default="")
    city: Mapped[str] = mapped_column(String)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    diet: Mapped[str] = mapped_column(String, default="nonveg")  # veg|jain|eggetarian|nonveg
    allergens: Mapped[list] = mapped_column(JSON, default=list)
    default_budget: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_eval: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Restaurant(Base):
    __tablename__ = "restaurants"
    id: Mapped[str] = mapped_column(String, primary_key=True)  # R001.. kept as supplied
    name: Mapped[str] = mapped_column(String)
    city: Mapped[str] = mapped_column(String, index=True)
    cuisine: Mapped[str] = mapped_column(String)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    rating: Mapped[float] = mapped_column(Float)
    open_hours: Mapped[str] = mapped_column(String)
    is_open: Mapped[bool] = mapped_column()
    price_band: Mapped[int] = mapped_column(Integer)
    # Untrusted free text. Stored for audit, NEVER returned by any API/MCP tool.
    description_raw: Mapped[str] = mapped_column(String, default="")
    injection_flag: Mapped[bool] = mapped_column(default=False)


class Dish(Base):
    __tablename__ = "dishes"
    id: Mapped[str] = mapped_column(String, primary_key=True)  # D0001..
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str] = mapped_column(String)
    veg_type: Mapped[str] = mapped_column(String)  # veg|egg|nonveg
    jain_friendly: Mapped[bool] = mapped_column()
    spice_level: Mapped[int] = mapped_column(Integer)
    allergens: Mapped[list] = mapped_column(JSON, default=list)
    price: Mapped[int] = mapped_column(Integer)
    prep_minutes: Mapped[int] = mapped_column(Integer)
    rating: Mapped[float] = mapped_column(Float)
    __table_args__ = (CheckConstraint("price > 0"), CheckConstraint("spice_level BETWEEN 0 AND 5"))


class Cart(Base):
    """One open cart per user. Active request constraints live here so an LLM
    omitting them from a tool call can never weaken them."""
    __tablename__ = "carts"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    restaurant_id: Mapped[str | None] = mapped_column(ForeignKey("restaurants.id"), nullable=True)
    status: Mapped[str] = mapped_column(String, default="open")  # open|ordered
    version: Mapped[int] = mapped_column(Integer, default=1)
    max_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_eta_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    extra_allergens: Mapped[list] = mapped_column(JSON, default=list)
    required_diet: Mapped[str | None] = mapped_column(String, nullable=True)
    items: Mapped[list["CartItem"]] = relationship(cascade="all, delete-orphan", lazy="selectin")
    # Partial unique index, not just a lookup index: a user accumulates one Cart row
    # per past order plus at most one "open" one, so the uniqueness only applies
    # to the open row -- the DB itself, not just application logic, now rejects a
    # concurrent second open cart for the same user.
    __table_args__ = (Index("ix_one_open_cart_unique", "user_id", unique=True,
                            sqlite_where=text("status = 'open'"),
                            postgresql_where=text("status = 'open'")),)


class CartItem(Base):
    __tablename__ = "cart_items"
    cart_id: Mapped[str] = mapped_column(ForeignKey("carts.id"), primary_key=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    quantity: Mapped[int] = mapped_column(Integer)
    __table_args__ = (CheckConstraint("quantity > 0"),)


class GroupOrder(Base):
    """A shared-link group order: a host picks a restaurant, friends join via
    the link and add their own items, host finalizes into their own Cart (then
    checks out through the normal preview/place flow, unchanged). Diet/allergen
    constraints here are tighten-only across every participant, same rule as a
    single Cart (CLAUDE.md #4) -- see services/group_orders.py."""
    __tablename__ = "group_orders"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    token_hash: Mapped[str] = mapped_column(String, unique=True)  # sha256 of the shared-link secret
    host_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    status: Mapped[str] = mapped_column(String, default="open")  # open|locked|cancelled
    required_diet: Mapped[str | None] = mapped_column(String, nullable=True)
    extra_allergens: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    items: Mapped[list["GroupOrderItem"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class GroupOrderItem(Base):
    __tablename__ = "group_order_items"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    group_order_id: Mapped[str] = mapped_column(ForeignKey("group_orders.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    user_name: Mapped[str] = mapped_column(String, default="")
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    quantity: Mapped[int] = mapped_column(Integer)
    __table_args__ = (CheckConstraint("quantity > 0"),)


class Confirmation(Base):
    __tablename__ = "confirmations"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    token_hash: Mapped[str] = mapped_column(String, unique=True)  # sha256 of the secret id
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    cart_id: Mapped[str] = mapped_column(ForeignKey("carts.id"), index=True)
    cart_version: Mapped[int] = mapped_column(Integer)
    payload_hash: Mapped[str] = mapped_column(String)
    total: Mapped[int] = mapped_column(Integer)
    eta_min: Mapped[int] = mapped_column(Integer)
    requires_high_value_ack: Mapped[bool] = mapped_column(default=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    cart_id: Mapped[str] = mapped_column(ForeignKey("carts.id"), unique=True)  # duplicate guard
    confirmation_id: Mapped[str] = mapped_column(ForeignKey("confirmations.id"), unique=True)
    status: Mapped[str] = mapped_column(String, default="PLACED")
    total: Mapped[int] = mapped_column(Integer)
    eta_min: Mapped[int] = mapped_column(Integer)
    placed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_transition_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    next_transition_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    items: Mapped[list["OrderItem"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class OrderItem(Base):
    __tablename__ = "order_items"
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), primary_key=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    name: Mapped[str] = mapped_column(String)
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[int] = mapped_column(Integer)


class OrderEvent(Base):
    __tablename__ = "order_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    status: Mapped[str] = mapped_column(String)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AuditLog(Base):
    """Written in its own session so rejections survive transaction rollback."""
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True)
    tool: Mapped[str] = mapped_column(String)
    decision: Mapped[str] = mapped_column(String)  # allow|reject
    reason: Mapped[str] = mapped_column(String, default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)  # redacted args only
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Conversation(Base):
    """One Genie chat thread. `state_json` holds serialized messages plus the
    confirmation/high-value flags tool_guard reads (see agent/state.py)."""
    __tablename__ = "conversations"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    state_json: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
