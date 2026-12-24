import asyncio

import httpx
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.main import app

TOOL_NAMES = {"search_restaurants", "get_menu", "add_to_cart", "view_cart",
             "preview_order", "place_order", "track_order", "cancel_order"}


def test_mcp_lists_8_tools_and_search_works(client):
    token = client.post("/api/eval/token", json={"diet": "veg", "city": "Bengaluru"}).json()["token"]

    async def _run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://mcp.local",
                                     headers={"Authorization": f"Bearer {token}"}) as http_client:
            async with streamable_http_client("http://mcp.local/mcp", http_client=http_client) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = (await session.list_tools()).tools
                    assert {t.name for t in tools} == TOOL_NAMES
                    result = await session.call_tool("search_restaurants", {"limit": 3})
                    assert result.structured_content["ok"] is True

                    # Section 5 of the Dec 2026 audit: a live search had passed
                    # cuisine="vegetarian" and gotten an empty result, because
                    # cuisine is a restaurant category (e.g. "South Indian"), not
                    # a diet. The tool's own description is the LLM's only
                    # signal here (CLAUDE.md #1: the rule itself still lives only
                    # in services/search.py) -- guard that it keeps saying so.
                    search_tool = next(t for t in tools if t.name == "search_restaurants")
                    assert "diet" in (search_tool.description or "").lower()
                    assert "vegetarian" in (search_tool.description or "").lower()

    asyncio.run(_run())
