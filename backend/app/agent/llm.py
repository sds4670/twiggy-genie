"""Tool-calling chat model, Gemini primary with automatic Groq failover -- same
bind_tools()/ainvoke() interface for either provider, so graph.py's caller never
needs its own per-provider branches. LLM_PROVIDER=groq is a manual single-provider
override (e.g. a standalone Groq eval run); it disables failover entirely. One
call per agent turn; no response caching needed at this scale."""
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_google_genai import ChatGoogleGenerativeAI

from ..core.config import settings


def _build_single(provider: str) -> BaseChatModel:
    if provider == "groq":
        from langchain_groq import ChatGroq
        return ChatGroq(model=settings.groq_model, groq_api_key=settings.groq_api_key,
                        temperature=0, max_retries=settings.llm_max_retries)
    return ChatGoogleGenerativeAI(model=settings.gemini_model, google_api_key=settings.google_api_key,
                                  temperature=0, max_retries=settings.llm_max_retries)


def build_llm(provider: str | None = None) -> BaseChatModel:
    """provider=None uses settings.llm_provider (back-compat: the pre-failover
    default). graph.py's failover loop passes each candidate explicitly."""
    return _build_single(provider or settings.llm_provider)


def provider_model_name(provider: str) -> str:
    return settings.groq_model if provider == "groq" else settings.gemini_model


def failover_candidates() -> list[str]:
    """The ordered providers one agent turn may try. LLM_PROVIDER="groq" forces
    a single provider (manual override, no failover). The default ("gemini") is
    Gemini-primary, and only adds Groq as a secondary if a key is configured --
    with no Groq key there is nothing to fail over to."""
    if settings.llm_provider == "groq":
        return ["groq"]
    candidates = ["gemini"]
    if settings.groq_api_key:
        candidates.append("groq")
    return candidates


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


_AVAILABILITY_HINTS = ("unavailable", "overloaded", "internal error", "service error",
                       "connection", "timed out", "timeout", "bad gateway", "temporarily")


def is_failover_eligible(exc: Exception) -> bool:
    """True only for an error a second provider can plausibly route around: a
    daily quota ceiling, or the provider itself being down/overloaded (5xx, or a
    connection/timeout failure). NOT true for a bare rate limit -- that recovers
    in seconds on the SAME provider and is already covered by each client's own
    max_retries, so failing over for it would abandon a provider that's about to
    recover. Also NOT true for config/auth errors (bad API key, bad request):
    switching providers can't fix those, so they should surface immediately
    instead of silently trying a second provider that will fail the same way."""
    kind = classify_llm_error(exc)
    if kind == "daily_quota":
        return True
    if kind == "rate_limited":
        return False
    status = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    message = str(getattr(exc, "message", None) or exc).lower()
    if isinstance(status, int) and status >= 500:
        return True
    return any(hint in message for hint in _AVAILABILITY_HINTS)


class AllProvidersFailedError(Exception):
    """Raised by agent_node when every candidate in failover_candidates() failed
    for this turn. Carries each provider's own exception so chat.py can log them
    and give the user one honest, combined message instead of only the last
    provider's error."""
    def __init__(self, errors: dict[str, Exception]):
        self.errors = errors
        detail = "; ".join(f"{p}: {e}" for p, e in errors.items())
        super().__init__(f"all LLM providers failed: {detail}")
