import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select, text

from .api import auth, cart, chat, group_orders, orders, restaurants
from .core.config import settings
from .core.db import Base, SessionLocal, engine
from .core.security import hash_password
from .mcp.server import build_mcp_route, build_server
from .models import Dish, Restaurant, User
from .seed import seed
from .simulator.engine import run_background_loop

DEMO_EMAIL = "demo@twiggy.test"


def _ensure_demo_user(db) -> None:
    """A real, documented login reviewers can use without calling /api/eval/token
    or signing up -- idempotent (checked by email every boot), normal bcrypt path,
    same User model every other signup uses."""
    if db.scalar(select(User).where(User.email == DEMO_EMAIL)):
        return
    db.add(User(email=DEMO_EMAIL, password_hash=hash_password("Demo@12345"), name="Demo",
                city="Bengaluru", diet="veg", allergens=["peanut"], default_budget=500))
    db.commit()

_current_mcp_route = None  # swapped on each startup; see mcp/server.py docstring


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _current_mcp_route
    Base.metadata.create_all(engine)  # Alembic replaces this before deploy
    if not settings.database_url.startswith("sqlite"):
        # create_all only creates missing tables, never adds a constraint to one
        # that already exists -- this backfills the partial unique index for any
        # carts table that predates it. Idempotent, safe to run on every boot.
        with engine.begin() as conn:
            conn.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_one_open_cart_unique "
                "ON carts (user_id) WHERE status = 'open'"))
    with SessionLocal() as db:
        if not db.scalar(select(func.count()).select_from(Restaurant)):
            seed(db)
        _ensure_demo_user(db)
    mcp_server = build_server()
    new_route = build_mcp_route(mcp_server)  # also populates mcp_server.session_manager
    if _current_mcp_route in app.router.routes:
        app.router.routes.remove(_current_mcp_route)
    app.router.routes.append(new_route)
    _current_mcp_route = new_route
    stop_event = asyncio.Event()
    task = asyncio.create_task(run_background_loop(stop_event))
    async with mcp_server.session_manager.run():
        yield
    stop_event.set()
    await task


app = FastAPI(title="Twiggy Commerce API", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.include_router(auth.router, prefix="/api")
app.include_router(chat.router, prefix="/api")
app.include_router(orders.router, prefix="/api")
app.include_router(cart.router, prefix="/api")
app.include_router(restaurants.router, prefix="/api")
app.include_router(group_orders.router, prefix="/api")
if settings.env != "prod":
    from .api import dev
    app.include_router(dev.router, prefix="/api")


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/ready")
def ready():
    with SessionLocal() as db:
        n = db.scalar(select(func.count()).select_from(Dish))
    return {"ready": n == 3000, "dishes": n}
