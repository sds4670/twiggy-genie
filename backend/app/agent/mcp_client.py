"""The agent is just another MCP client of our own /mcp server -- it never calls
services directly, so the guard and the server's own re-validation are the only
things standing between the LLM and a real order (CLAUDE.md #8)."""
import asyncio
from contextlib import asynccontextmanager

import httpx
from mcp import types
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from ..core.config import settings


@asynccontextmanager
async def mcp_session(token: str):
    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as http_client:
        async with streamable_http_client(settings.agent_mcp_url, http_client=http_client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session


# The 8 tool schemas never change at runtime (CLAUDE.md #2: exactly 8 fixed tools),
# so agent_node calling list_tool_schemas on every single LLM round-trip was opening
# a whole new MCP session (HTTP connect + streamable-http handshake + initialize)
# just to re-fetch the same list -- cache it process-wide after the first real fetch.
_tool_schema_cache: list[types.Tool] | None = None
_cache_lock = asyncio.Lock()


async def list_tool_schemas(token: str) -> list[types.Tool]:
    global _tool_schema_cache
    if _tool_schema_cache is not None:
        return _tool_schema_cache
    async with _cache_lock:
        if _tool_schema_cache is None:
            async with mcp_session(token) as session:
                _tool_schema_cache = (await session.list_tools()).tools
    return _tool_schema_cache


async def call_tool(token: str, name: str, args: dict) -> dict:
    async with mcp_session(token) as session:
        result = await session.call_tool(name, args)
        return result.structured_content or {}
