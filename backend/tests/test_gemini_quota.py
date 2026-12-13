from app.llm.gemini import _is_daily_quota, _is_transient


class ProviderError(Exception):
    def __init__(self, message: str, code: int = 429) -> None:
        super().__init__(message)
        self.code = code


def test_daily_quota_is_not_retryable():
    error = ProviderError(
        "RESOURCE_EXHAUSTED: GenerateRequestsPerDayPerProjectPerModel quota exceeded"
    )
    assert _is_daily_quota(error)
    assert not _is_transient(error)


def test_per_minute_rate_limit_remains_retryable():
    error = ProviderError("RESOURCE_EXHAUSTED: requests per minute limit exceeded")
    assert not _is_daily_quota(error)
    assert _is_transient(error)


def test_server_errors_remain_retryable():
    error = ProviderError("service unavailable", code=503)
    assert not _is_daily_quota(error)
    assert _is_transient(error)
