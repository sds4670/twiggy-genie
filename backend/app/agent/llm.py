"""Tool-calling chat model, Gemini by default with an optional Groq fallback
(LLM_PROVIDER=groq) -- same bind_tools()/ainvoke() interface either way, so
graph.py never needs to know which provider is live. One call per agent turn;
no response caching needed at this scale."""
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_google_genai import ChatGoogleGenerativeAI

from ..core.config import settings


def build_llm() -> BaseChatModel:
    if settings.llm_provider == "groq":
        from langchain_groq import ChatGroq
        return ChatGroq(model=settings.groq_model, groq_api_key=settings.groq_api_key,
                        temperature=0, max_retries=settings.llm_max_retries)
    return ChatGoogleGenerativeAI(model=settings.gemini_model, google_api_key=settings.google_api_key,
                                  temperature=0, max_retries=settings.llm_max_retries)


def mcp_tool_to_schema(tool) -> dict:
    """MCP `types.Tool` -> the OpenAI-style function schema `bind_tools` accepts."""
    return {"name": tool.name, "description": tool.description or "", "parameters": tool.input_schema}


def classify_llm_error(exc: Exception) -> str:
    """"daily_quota" (a free-tier per-day cap -- will not recover until the quota
    window rolls over, so never worth retrying within this process), "rate_limited"
    (a transient per-minute/per-second cap, worth a short retry later), or "other".
    Keyed off the provider's own error text/code rather than a specific exception
    class, since Gemini (google.genai.errors.APIError) and Groq (groq.APIStatusError)
    use different exception types for the same 429 condition."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    message = str(getattr(exc, "message", None) or exc).lower()
    if code != 429 and "resource_exhausted" not in message and "429" not in message \
            and "rate_limit" not in message and "quota" not in message:
        return "other"
    if "per day" in message or "requests per day" in message or "daily" in message:
        return "daily_quota"
    return "rate_limited"
