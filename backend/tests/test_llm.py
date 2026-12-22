from app.agent.llm import classify_llm_error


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
