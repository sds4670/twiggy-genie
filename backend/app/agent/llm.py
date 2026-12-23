"""Tool-calling chat model, Gemini primary with automatic Groq failover -- same
bind_tools()/ainvoke() interface for either provider, so graph.py's caller never
needs its own per-provider branches. LLM_PROVIDER=groq is a manual single-provider
override (e.g. a standalone Groq eval run); it disables failover entirely. One
call per agent turn; no response caching needed at this scale."""
import random
import time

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


def _base_candidates() -> list[str]:
    if settings.llm_provider == "groq":
        return ["groq"]
    candidates = ["gemini"]
    if settings.groq_api_key:
        candidates.append("groq")
    return candidates


# ------------------------------------------------------------- cooldown state ----
# Per-provider circuit-breaker, process-wide (one backend process; no cross-process
# store needed at this scale). Without this, a provider that just failed with a
# daily-quota error gets tried again on literally the NEXT chat turn -- a wasted
# request (plus its own max_retries) and extra latency on every single turn for the
# rest of the day. A short exponential-backoff-with-jitter cooldown instead for an
# outage/timeout, since those can clear in seconds and a fixed long cooldown would
# keep routing around a provider well after it recovered.
_cooldown_until: dict[str, float] = {}       # provider -> time.monotonic() deadline
_consecutive_failures: dict[str, int] = {}   # provider -> failures since last success

_DAILY_QUOTA_COOLDOWN_S = 30 * 60   # retry a quota-exhausted provider at most every 30 min
_OUTAGE_BASE_COOLDOWN_S = 5.0
_OUTAGE_MAX_COOLDOWN_S = 120.0
_JITTER_FRACTION = 0.2


def _cooldown_duration(kind: str, consecutive_failures: int) -> float:
    if kind == "daily_quota":
        return _DAILY_QUOTA_COOLDOWN_S
    base = min(_OUTAGE_BASE_COOLDOWN_S * (2 ** min(consecutive_failures, 5)), _OUTAGE_MAX_COOLDOWN_S)
    return base * (1 + random.uniform(-_JITTER_FRACTION, _JITTER_FRACTION))


def mark_cooldown(provider: str, exc: Exception) -> None:
    """Called after a failover-eligible failure. Raises the provider's streak so a
    repeated outage backs off further each time (capped), and daily-quota errors
    get their own longer, fixed cooldown regardless of streak."""
    kind = classify_llm_error(exc)
    fails = _consecutive_failures.get(provider, 0) + 1
    _consecutive_failures[provider] = fails
    _cooldown_until[provider] = time.monotonic() + _cooldown_duration(kind, fails)


def clear_cooldown(provider: str) -> None:
    """Called after a successful call -- a recovered provider should be trusted
    again immediately, not stay penalized for a past streak."""
    _consecutive_failures.pop(provider, None)
    _cooldown_until.pop(provider, None)


def in_cooldown(provider: str) -> bool:
    deadline = _cooldown_until.get(provider)
    return deadline is not None and time.monotonic() < deadline


def provider_status() -> dict:
    """Safe-to-expose reliability snapshot: which providers are configured, in
    cooldown, and their recent failure streak -- never a credential or key value,
    never the raw provider error text (which can echo back request content)."""
    out = {}
    for provider in ("gemini", "groq"):
        configured = bool(settings.google_api_key) if provider == "gemini" else bool(settings.groq_api_key)
        out[provider] = {
            "configured": configured,
            "in_cooldown": in_cooldown(provider) if configured else False,
            "consecutive_failures": _consecutive_failures.get(provider, 0),
        }
    return out


def failover_candidates() -> list[str]:
    """The ordered providers one agent turn may try, with providers currently in
    cooldown deprioritized. LLM_PROVIDER="groq" forces a single provider (manual
    override, no failover). The default ("gemini") is Gemini-primary, and only
    adds Groq as a secondary if a key is configured -- with no Groq key there is
    nothing to fail over to. Never returns an empty list: if every candidate
    happens to be cooling down, the full ordered list is returned anyway -- a
    cooldown is a probabilistic skip to save a doomed request, never a hard
    circuit-breaker that could leave a turn with nothing to try at all."""
    candidates = _base_candidates()
    available = [p for p in candidates if not in_cooldown(p)]
    return available or candidates


def mcp_tool_to_schema(tool) -> dict:
    """MCP `types.Tool` -> the OpenAI-style function schema `bind_tools` accepts."""
    return {"name": tool.name, "description": tool.description or "", "parameters": tool.input_schema}


_AUTH_ERROR_HINTS = ("api key not valid", "api_key_invalid", "invalid api key", "unauthenticated",
                     "access_token_type_unsupported", "permission_denied", "invalid_api_key",
                     "incorrect api key")


def classify_llm_error(exc: Exception) -> str:
    """"daily_quota" (a free-tier per-day cap -- will not recover until the quota
    window rolls over, so never worth retrying within this process), "rate_limited"
    (a transient per-minute/per-second cap -- by the time this function sees the
    exception, the client's own bounded max_retries has already tried and failed to
    outlast it), "auth_error" (this provider's own credential is bad/revoked/
    misconfigured -- isolated to this provider, an independent credential on a
    second provider is unaffected), or "other". Keyed off the provider's own error
    text/code rather than a specific exception class, since Gemini
    (google.genai.errors.APIError) and Groq (groq.APIStatusError) use different
    exception types for the same conditions."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    message = str(getattr(exc, "message", None) or exc).lower()
    if code == 429 or "resource_exhausted" in message or "429" in message \
            or "rate_limit" in message or "quota" in message:
        if "per day" in message or "requests per day" in message or "daily" in message:
            return "daily_quota"
        return "rate_limited"
    if code in (401, 403) or any(hint in message for hint in _AUTH_ERROR_HINTS):
        return "auth_error"
    return "other"


_AVAILABILITY_HINTS = ("unavailable", "overloaded", "internal error", "service error",
                       "connection", "timed out", "timeout", "bad gateway", "temporarily")


def is_failover_eligible(exc: Exception) -> bool:
    """True for anything a second, independently-credentialed provider can
    plausibly route around: a daily quota ceiling; a transient rate limit that
    has ALREADY survived the client's own bounded max_retries and still reached
    us (at that point there is nothing more to gain from waiting longer on the
    same provider -- an independent provider with its own separate quota is worth
    one attempt before giving up the whole turn); the provider itself being down/
    overloaded (5xx, or a connection/timeout failure); or this provider's own
    credential being bad/revoked (auth_error) -- that is isolated to this one
    provider's key, so a second provider with its own independent credential is
    completely unaffected by it and is worth trying. NOT true for a generic
    client/request error (malformed input, unsupported parameter): that would
    almost certainly fail identically on any provider, so failing over gains
    nothing and would only hide the real problem behind a confusing provider
    swap."""
    kind = classify_llm_error(exc)
    if kind in ("daily_quota", "rate_limited", "auth_error"):
        return True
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
