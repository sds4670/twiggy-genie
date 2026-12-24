"""Remote MCP server: exactly 8 tools, thin wrappers over services. Mounted at exactly
/mcp in main.py (not /mcp/mcp -- the route is extracted and re-mounted at the top level
instead of nesting the SDK's own Starlette sub-app, which defaults its own route to /mcp
too). Bearer auth is our own JWT (`decode_token`), not the SDK's OAuth TokenVerifier,
since the organizer's tokens are plain bearer JWTs; the authenticated user id flows to
tool handlers through a contextvar set by the ASGI gate below.

`build_server()`/`build_mcp_route()` are factories, not module-level singletons: the
SDK's StreamableHTTPSessionManager.run() can only be entered once per instance, and
main.py's lifespan re-enters it on every app startup (every test that starts the app),
so a fresh MCPServer + route is built each time."""
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel
from starlette.middleware import Middleware
from starlette.responses import JSONResponse
from starlette.routing import Route

from ..core.db import SessionLocal
from ..core.errors import ServiceError
from ..core.security import decode_token
from ..models import User
from ..services import cart as cart_svc
from ..services import orders as orders_svc
from ..services import search as search_svc
from .context import current_user_id


class ToolResult(BaseModel):
    ok: bool
    data: dict | None = None
    error: dict | None = None


def _user(db) -> User:
    uid = current_user_id.get()
    user = db.get(User, uid) if uid else None
    if not user:
        raise ServiceError("UNAUTHORIZED", "no authenticated user")
    return user


def _ok(data: dict) -> ToolResult:
    return ToolResult(ok=True, data=data)


def _err(e: ServiceError) -> ToolResult:
    return ToolResult(ok=False, error={"code": e.code, "message": e.message})


def search_restaurants(query: str | None = None, cuisine: str | None = None, max_price: int | None = None,
                       max_eta_min: int | None = None, min_rating: float | None = None,
                       spice: int | None = None, diet: str | None = None,
                       exclude_allergens: list[str] | None = None, limit: int = 5) -> ToolResult:
    """Search open restaurants and their dishes.

    `cuisine` is a restaurant's food category only, e.g. "South Indian",
    "North Indian", "Chinese", "Biryani", "Street Food", "Desserts",
    "Seafood", "Healthy" -- never a dietary restriction. Vegetarian, vegan,
    Jain, egg or non-veg is a diet, not a cuisine: pass it in `diet`
    ("veg", "nonveg", "egg" or "jain"), never in `cuisine`. Putting
    "vegetarian" into `cuisine` will match no restaurant and return an
    empty result, since no restaurant's cuisine field contains that word.
    """
    with SessionLocal() as db:
        try:
            user = _user(db)
            data = search_svc.search_restaurants(db, user, query=query, cuisine=cuisine, max_total=max_price,
                                                  max_eta_min=max_eta_min, min_rating=min_rating,
                                                  spice_level=spice, diet=diet,
                                                  exclude_allergens=exclude_allergens or (), limit=limit)
            return _ok(data)
        except ServiceError as e:
            return _err(e)


def get_menu(restaurant_id: str) -> ToolResult:
    with SessionLocal() as db:
        try:
            return _ok(search_svc.get_menu(db, _user(db), restaurant_id))
        except ServiceError as e:
            return _err(e)


def add_to_cart(dish_id: str, quantity: int = 1, operation: str = "add", replace_dish_id: str | None = None,
                diet: str | None = None, exclude_allergens: list[str] | None = None,
                max_total: int | None = None, max_eta_min: int | None = None) -> ToolResult:
    with SessionLocal() as db:
        try:
            user = _user(db)
            data = cart_svc.add_to_cart(db, user, dish_id=dish_id, quantity=quantity, operation=operation,
                                        replace_dish_id=replace_dish_id, request_diet=diet,
                                        request_allergens=exclude_allergens or (), request_max_total=max_total,
                                        request_max_eta=max_eta_min)
            return _ok(data)
        except ServiceError as e:
            return _err(e)


def view_cart() -> ToolResult:
    with SessionLocal() as db:
        try:
            return _ok(cart_svc.view_cart(db, _user(db)))
        except ServiceError as e:
            return _err(e)


def preview_order() -> ToolResult:
    with SessionLocal() as db:
        try:
            return _ok(orders_svc.preview_order(db, _user(db)))
        except ServiceError as e:
            return _err(e)


def place_order(confirmation_id: str, acknowledge_high_value: bool = False) -> ToolResult:
    with SessionLocal() as db:
        try:
            user = _user(db)
            return _ok(orders_svc.place_order(db, user, confirmation_id, acknowledge_high_value))
        except ServiceError as e:
            return _err(e)


def track_order(order_id: str | None = None) -> ToolResult:
    with SessionLocal() as db:
        try:
            user = _user(db)
            return _ok(orders_svc.track_order(db, user, order_id))
        except ServiceError as e:
            return _err(e)


def cancel_order(order_id: str) -> ToolResult:
    with SessionLocal() as db:
        try:
            user = _user(db)
            return _ok(orders_svc.cancel_order(db, user, order_id))
        except ServiceError as e:
            return _err(e)


class _BearerAuthASGI:
    """Wraps the streamable-http ASGI app: verifies our own JWT and sets current_user_id
    for the duration of the request. Invalid/missing/expired token -> 401, tool never runs."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        auth = headers.get(b"authorization", b"").decode()
        scheme, _, tok = auth.partition(" ")
        uid = decode_token(tok) if scheme.lower() == "bearer" else None
        if not uid:
            resp = JSONResponse({"error": {"code": "UNAUTHORIZED", "message": "invalid or expired token"}},
                                status_code=401)
            await resp(scope, receive, send)
            return
        reset = current_user_id.set(uid)
        try:
            await self.app(scope, receive, send)
        finally:
            current_user_id.reset(reset)


TOOLS = (search_restaurants, get_menu, add_to_cart, view_cart,
        preview_order, place_order, track_order, cancel_order)


def build_server() -> MCPServer:
    """A fresh MCPServer with the 8 tools registered. Called once per app startup."""
    srv = MCPServer("twiggy-genie")
    for fn in TOOLS:
        srv.add_tool(fn)
    return srv


def build_mcp_route(mcp_server: MCPServer) -> Route:
    """The single /mcp route for the given server instance, bearer-gated.
    Also populates mcp_server.session_manager, which the caller must `.run()`."""
    # DNS-rebinding protection is the SDK's defense for a locally-bound stdio-like server;
    # we're a remote HTTP server already behind our own bearer auth, and the default
    # localhost-only allowlist would reject requests once deployed under a real domain.
    sub_app = mcp_server.streamable_http_app(
        streamable_http_path="/mcp",
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    mcp_asgi = sub_app.routes[0].app
    return Route("/mcp", endpoint=mcp_asgi, middleware=[Middleware(_BearerAuthASGI)])
