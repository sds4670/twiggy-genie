"""The agent is just another MCP client of our own /mcp server -- it never calls
services directly, so the guard and the server's own re-validation are the only
things standing between the LLM and a real order (CLAUDE.md #8)."""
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


async def list_tool_schemas(token: str) -> list[types.Tool]:
    async with mcp_session(token) as session:
        return (await session.list_tools()).tools


async def call_tool(token: str, name: str, args: dict) -> dict:
    async with mcp_session(token) as session:
        result = await session.call_tool(name, args)
        return result.structured_content or {}
