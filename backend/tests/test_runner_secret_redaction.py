import pytest

from app.runner import unexpected_error_summary


@pytest.mark.parametrize(
    ("message", "credentials"),
    [
        ("login failed while typing s3cret-value", {"password": "s3cret-value"}),
        ("token=abc123; retry failed", {"token": "abc123"}),
        ("multiple values alpha and beta", {"first": "alpha", "second": "beta"}),
    ],
)
def test_run_error_summary_redacts_transient_credentials(message, credentials):
    summary = unexpected_error_summary(RuntimeError(message), credentials)

    for secret in credentials.values():
        assert secret not in summary
    assert "***" in summary


def test_run_error_summary_remains_bounded_and_single_line():
    summary = unexpected_error_summary(RuntimeError("x" * 500 + "\nsecond line"), {})

    assert len(summary) <= len("Unexpected error (RuntimeError): ") + 240
    assert "\n" not in summary
    assert "\r" not in summary


def test_run_error_summary_handles_empty_exception_message():
    summary = unexpected_error_summary(RuntimeError(""), {})

    assert "No exception message was provided" in summary
