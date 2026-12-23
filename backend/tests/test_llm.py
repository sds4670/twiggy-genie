from dataclasses import replace

from app.agent import llm as llm_mod
from app.agent.llm import classify_llm_error, failover_candidates, is_failover_eligible


class _FakeAPIError(Exception):
    """Mirrors the fields google.genai.errors.APIError actually sets (code, message),
    without needing the real SDK's constructor (which wants a response object)."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def test_classify_daily_quota_exhaustion():
    exc = _FakeAPIError(429, "Generate content requests per day limit exceeded on Free Tier.")
    assert classify_llm_error(exc) == "daily_quota"


def test_classify_transient_rate_limit():
    exc = _FakeAPIError(429, "Resource has been exhausted (e.g. check quota). Retry in 2s.")
    assert classify_llm_error(exc) == "rate_limited"


def test_classify_other_error_not_misreported_as_quota():
    exc = _FakeAPIError(500, "internal error")
    assert classify_llm_error(exc) == "other"


def test_classify_groq_style_status_code_attr():
    class _GroqLikeError(Exception):
        status_code = 429
        message = "rate_limit_exceeded: please retry after 1.2s"
    assert classify_llm_error(_GroqLikeError()) == "rate_limited"


def test_classify_plain_exception_with_daily_in_text():
    assert classify_llm_error(RuntimeError("429 quota exceeded: daily request limit reached")) == "daily_quota"


# ---------------------------------------------------------- failover eligibility ----

def test_daily_quota_is_failover_eligible():
    exc = _FakeAPIError(429, "Generate content requests per day limit exceeded on Free Tier.")
    assert is_failover_eligible(exc) is True


def test_transient_rate_limit_is_not_failover_eligible():
    """A bare rate limit recovers on the SAME provider in seconds (covered by that
    client's own max_retries); failing over for it would abandon a provider that's
    about to recover."""
    exc = _FakeAPIError(429, "Resource has been exhausted (e.g. check quota). Retry in 2s.")
    assert is_failover_eligible(exc) is False


def test_5xx_provider_outage_is_failover_eligible():
    exc = _FakeAPIError(503, "The model is overloaded. Please try again later.")
    assert is_failover_eligible(exc) is True


def test_connection_error_text_is_failover_eligible():
    assert is_failover_eligible(RuntimeError("Connection reset by peer")) is True


def test_auth_error_is_not_failover_eligible():
    """A bad/missing API key is a config problem on THIS provider -- switching
    providers can't fix it, so it should surface immediately, not silently try a
    second provider that will fail the exact same way."""
    exc = _FakeAPIError(401, "API key not valid. Please pass a valid API key.")
    assert is_failover_eligible(exc) is False


# ------------------------------------------------------------- failover_candidates ----

def test_failover_candidates_default_tries_gemini_then_groq(monkeypatch):
    monkeypatch.setattr(llm_mod, "settings", replace(llm_mod.settings, llm_provider="gemini", groq_api_key="gsk_x"))
    assert failover_candidates() == ["gemini", "groq"]


def test_failover_candidates_no_groq_key_is_gemini_only(monkeypatch):
    monkeypatch.setattr(llm_mod, "settings", replace(llm_mod.settings, llm_provider="gemini", groq_api_key=""))
    assert failover_candidates() == ["gemini"]


def test_failover_candidates_manual_groq_override_disables_failover(monkeypatch):
    monkeypatch.setattr(llm_mod, "settings", replace(llm_mod.settings, llm_provider="groq", groq_api_key="gsk_x"))
    assert failover_candidates() == ["groq"]
