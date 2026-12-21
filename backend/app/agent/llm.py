"""Gemini tool-calling chat model. One call per agent turn; no caching needed at this scale."""
from langchain_google_genai import ChatGoogleGenerativeAI

from ..core.config import settings


def build_llm() -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(model=settings.gemini_model, google_api_key=settings.google_api_key,
                                  temperature=0)


def mcp_tool_to_schema(tool) -> dict:
    """MCP `types.Tool` -> the OpenAI-style function schema `bind_tools` accepts."""
    return {"name": tool.name, "description": tool.description or "", "parameters": tool.input_schema}
