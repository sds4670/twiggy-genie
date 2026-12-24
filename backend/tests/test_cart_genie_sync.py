"""Dec 2026 sprint, Priority 2: cart state must be one single source of truth
(the real Cart/CartItem rows) regardless of which adapter wrote or reads it --
REST and the agent's MCP tools must never drift. Uses the same real MCP-protocol
client pattern as test_mcp.py (ASGITransport + streamable_http_client +
ClientSession), which is exactly what app/agent/mcp_client.py's call_tool()
does over a real socket -- the only part this skips is the LLM's own choice of
which tool to call, which would require live Gemini/Groq quota to test
honestly and is out of scope for this file."""
import asyncio

import httpx
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.main import app

SAFE_DISH = "D0001"  # R001, no allergens, veg, Rs 343


def _mcp(token):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://mcp.local",
                             headers={"Authorization": f"Bearer {token}"})


async def _call(session, name, args=None):
    result = await session.call_tool(name, args or {})
    return result.structured_content


def test_item_added_via_rest_is_immediately_visible_to_genies_mcp_tools(client):
    token = client.post("/api/eval/token", json={"diet": "veg", "city": "Bengaluru"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    client.post("/api/cart/item", json={"dish_id": SAFE_DISH, "quantity": 2}, headers=headers)

    async def _run():
        async with _mcp(token) as http_client:
            async with streamable_http_client("http://mcp.local/mcp", http_client=http_client) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    cart = await _call(session, "view_cart")
                    assert cart["ok"] is True
                    items = cart["data"]["items"]
                    assert any(it["dish_id"] == SAFE_DISH and it["quantity"] == 2 for it in items)

                    preview = await _call(session, "preview_order")
                    assert preview["ok"] is True
                    assert preview["data"]["total"] == cart["data"]["total"]

    asyncio.run(_run())


def test_item_added_via_genies_mcp_tool_is_immediately_visible_to_rest(client):
    token = client.post("/api/eval/token", json={"diet": "veg", "city": "Bengaluru"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    async def _run():
        async with _mcp(token) as http_client:
            async with streamable_http_client("http://mcp.local/mcp", http_client=http_client) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    added = await _call(session, "add_to_cart", {"dish_id": SAFE_DISH, "quantity": 3})
                    assert added["ok"] is True

    asyncio.run(_run())

    rest_cart = client.get("/api/cart", headers=headers).json()
    assert any(it["dish_id"] == SAFE_DISH and it["quantity"] == 3 for it in rest_cart["items"])


def test_cart_modified_via_rest_after_genies_preview_invalidates_confirmation(client):
    """A preview issued through Genie's MCP tools, then the cart changed through
    the plain REST cart editor (e.g. a quantity stepper) -- place_order via
    either adapter must reject the now-stale confirmation, never silently
    charge the old total."""
    token = client.post("/api/eval/token", json={"diet": "veg", "city": "Bengaluru"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    client.post("/api/cart/item", json={"dish_id": SAFE_DISH, "quantity": 1}, headers=headers)

    conf_id = {}

    async def _preview():
        async with _mcp(token) as http_client:
            async with streamable_http_client("http://mcp.local/mcp", http_client=http_client) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    preview = await _call(session, "preview_order")
                    conf_id["v"] = preview["data"]["confirmation_id"]

    asyncio.run(_preview())

    client.post("/api/cart/item", json={"dish_id": SAFE_DISH, "quantity": 1, "operation": "set"}, headers=headers)

    r = client.post("/api/orders/confirm", params={"confirmation_id": conf_id["v"]}, headers=headers)
    assert r.status_code == 409
