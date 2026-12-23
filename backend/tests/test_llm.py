from dataclasses import replace

import pytest

from app.agent import llm as llm_mod
from app.agent.llm import (classify_llm_error, clear_cooldown, failover_candidates, in_cooldown,
                           is_failover_eligible, mark_cooldown, provider_status)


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


def test_transient_rate_limit_is_failover_eligible_after_retries_exhausted():
    """By the time this exception reaches is_failover_eligible, the client's own
    bounded max_retries has ALREADY tried and failed to outlast the rate limit on
    the same provider -- there is nothing more to gain from waiting longer there,
    so an independently-rate-limited second provider is worth one attempt before
    giving up the whole turn. (Previously this returned False; reversed after a
    live production outage showed that a 429 which survives retries still needs
    somewhere to go.)"""
    exc = _FakeAPIError(429, "Resource has been exhausted (e.g. check quota). Retry in 2s.")
    assert is_failover_eligible(exc) is True


def test_5xx_provider_outage_is_failover_eligible():
    exc = _FakeAPIError(503, "The model is overloaded. Please try again later.")
    assert is_failover_eligible(exc) is True


def test_connection_error_text_is_failover_eligible():
    assert is_failover_eligible(RuntimeError("Connection reset by peer")) is True


def test_auth_error_is_failover_eligible():
    """A bad/revoked API key is isolated to THIS provider's own credential -- a
    second, independently-credentialed provider (Groq) is completely unaffected
    by Gemini's key being broken, so it is worth trying rather than failing the
    whole turn immediately. Found live in production: Gemini's key returned 401
    UNAUTHENTICATED ("API key not valid") and the agent gave up without ever
    trying Groq, even though Groq was configured and working."""
    exc = _FakeAPIError(401, "API key not valid. Please pass a valid API key.")
    assert classify_llm_error(exc) == "auth_error"
    assert is_failover_eligible(exc) is True


def test_bad_request_error_is_not_failover_eligible():
    """A malformed request (bad tool schema, unsupported parameter) would almost
    certainly fail identically on a second provider -- failing over gains nothing
    and only hides the real bug behind a confusing provider swap."""
    exc = _FakeAPIError(400, "Invalid value for 'temperature': must be between 0 and 2.")
    assert classify_llm_error(exc) == "other"
    assert is_failover_eligible(exc) is False


# --------------------------------------------------- end-to-end failover scenarios ----
# Regression coverage for the specific scenarios asked for after a live production
# outage: daily quota exhaustion, a temporary 429 that survives retries, a provider
# timeout, missing secondary credentials, and a successful fallback -- each verified
# through the real failover_candidates()/is_failover_eligible() pair, not just one
# function in isolation.

def test_daily_quota_exhaustion_scenario_is_eligible_and_cooled_down():
    exc = _FakeAPIError(429, "Generate content requests per day limit exceeded on Free Tier.")
    assert classify_llm_error(exc) == "daily_quota"
    assert is_failover_eligible(exc) is True
    mark_cooldown("gemini", exc)
    assert in_cooldown("gemini") is True
    clear_cooldown("gemini")


def test_temporary_429_after_retries_scenario_is_eligible_and_cooled_down():
    exc = _FakeAPIError(429, "Resource has been exhausted (e.g. check quota). Retry in 2s.")
    assert classify_llm_error(exc) == "rate_limited"
    assert is_failover_eligible(exc) is True
    mark_cooldown("gemini", exc)
    assert in_cooldown("gemini") is True
    clear_cooldown("gemini")


def test_provider_timeout_scenario_is_eligible():
    exc = TimeoutError("gemini request exceeded the 30s timeout")
    assert is_failover_eligible(exc) is True


def test_missing_secondary_credentials_means_no_failover_candidate(monkeypatch):
    """With no GROQ_API_KEY configured, failover_candidates() must never silently
    invent a second candidate -- Gemini alone is the only thing to try, and any
    failure there (however eligible) has nowhere else to go."""
    monkeypatch.setattr(llm_mod, "settings", replace(llm_mod.settings, llm_provider="gemini",
                                                      groq_api_key=""))
    clear_cooldown("gemini")
    assert llm_mod.failover_candidates() == ["gemini"]


def test_auth_error_scenario_fails_over_to_configured_groq(monkeypatch):
    """The exact live production scenario: Gemini's own API key is invalid, Groq is
    configured with its own independent key -- the turn must still succeed via Groq,
    never silently give up just because Gemini's credential is broken."""
    monkeypatch.setattr(llm_mod, "settings", replace(llm_mod.settings, llm_provider="gemini",
                                                      groq_api_key="gsk_configured"))
    clear_cooldown("gemini")
    clear_cooldown("groq")
    exc = _FakeAPIError(401, "API key not valid. Please pass a valid API key.")
    assert is_failover_eligible(exc) is True
    assert llm_mod.failover_candidates() == ["gemini", "groq"]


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


# ------------------------------------------------------------------- cooldown ----

@pytest.fixture(autouse=True)
def _clear_cooldown_state():
    """Cooldown state is process-wide (llm.py's module-level dicts) -- reset it
    around every test in this file so one test's cooldown can't leak into another."""
    clear_cooldown("gemini")
    clear_cooldown("groq")
    yield
    clear_cooldown("gemini")
    clear_cooldown("groq")


def test_mark_cooldown_puts_provider_in_cooldown():
    assert not in_cooldown("gemini")
    mark_cooldown("gemini", _FakeAPIError(503, "the model is overloaded"))
    assert in_cooldown("gemini")


def test_clear_cooldown_removes_it():
    mark_cooldown("gemini", _FakeAPIError(503, "the model is overloaded"))
    clear_cooldown("gemini")
    assert not in_cooldown("gemini")


def test_failover_candidates_deprioritizes_a_cooling_down_provider(monkeypatch):
    """A provider in cooldown shouldn't be tried first on the very next turn --
    the whole point is to skip a request we expect to fail again."""
    monkeypatch.setattr(llm_mod, "settings", replace(llm_mod.settings, llm_provider="gemini", groq_api_key="gsk_x"))
    mark_cooldown("gemini", _FakeAPIError(429, "requests per day limit exceeded"))
    assert failover_candidates() == ["groq"]


def test_failover_candidates_never_returns_empty_even_if_everything_cooling_down(monkeypatch):
    """A cooldown is a probabilistic skip, never a hard circuit-breaker that could
    leave a turn with no provider to even attempt."""
    monkeypatch.setattr(llm_mod, "settings", replace(llm_mod.settings, llm_provider="gemini", groq_api_key="gsk_x"))
    mark_cooldown("gemini", _FakeAPIError(429, "requests per day limit exceeded"))
    mark_cooldown("groq", _FakeAPIError(503, "overloaded"))
    assert failover_candidates() == ["gemini", "groq"]


def test_daily_quota_cooldown_is_much_longer_than_an_outage_cooldown():
    mark_cooldown("gemini", _FakeAPIError(429, "requests per day limit exceeded"))
    quota_deadline = llm_mod._cooldown_until["gemini"]
    clear_cooldown("gemini")
    mark_cooldown("gemini", _FakeAPIError(503, "overloaded"))
    outage_deadline = llm_mod._cooldown_until["gemini"]
    assert quota_deadline > outage_deadline


def test_provider_status_reports_configured_and_cooldown_without_credentials(monkeypatch):
    monkeypatch.setattr(llm_mod, "settings",
                        replace(llm_mod.settings, google_api_key="secret-gemini-key", groq_api_key=""))
    clear_cooldown("gemini")
    mark_cooldown("gemini", _FakeAPIError(503, "overloaded"))
    status = provider_status()
    assert status["gemini"]["configured"] is True
    assert status["gemini"]["in_cooldown"] is True
    assert status["gemini"]["consecutive_failures"] == 1
    assert status["groq"]["configured"] is False
    assert status["groq"]["in_cooldown"] is False
    dumped = str(status)
    assert "secret-gemini-key" not in dumped
    clear_cooldown("gemini")
