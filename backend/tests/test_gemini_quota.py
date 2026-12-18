import httpx

from app.llm.gemini import _is_daily_quota, _is_transient


class ProviderError(Exception):
    def __init__(self, message: str, code: int | None = 429) -> None:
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


def test_503_in_message_is_retryable_without_sdk_status_attribute():
    error = ProviderError("503 UNAVAILABLE: The model is currently experiencing high demand", code=None)
    assert not _is_daily_quota(error)
    assert _is_transient(error)


def test_429_in_message_is_retryable_without_sdk_status_attribute():
    error = ProviderError("429 RESOURCE_EXHAUSTED: requests per minute limit exceeded", code=None)
    assert not _is_daily_quota(error)
    assert _is_transient(error)


def test_daily_quota_message_is_still_not_retryable_without_status_attribute():
    error = ProviderError(
        "429 RESOURCE_EXHAUSTED: GenerateRequestsPerDayPerProjectPerModel quota exceeded",
        code=None,
    )
    assert _is_daily_quota(error)
    assert not _is_transient(error)


def test_remote_protocol_error_without_http_status_is_retryable():
    error = httpx.RemoteProtocolError("Server disconnected without sending a response")
    assert _is_transient(error)


def test_network_and_timeout_errors_without_http_status_are_retryable():
    assert _is_transient(httpx.ConnectError("connection reset"))
    assert _is_transient(httpx.ReadTimeout("read timed out"))


def test_non_transport_errors_without_transient_status_are_not_retryable():
    assert not _is_transient(ValueError("invalid request payload"))
