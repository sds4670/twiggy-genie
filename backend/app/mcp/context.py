"""Per-request authenticated user id. Set by the bearer-auth ASGI gate in server.py
before each MCP request reaches the tool handlers; read by every tool wrapper."""
from contextvars import ContextVar

current_user_id: ContextVar[str | None] = ContextVar("current_user_id", default=None)
