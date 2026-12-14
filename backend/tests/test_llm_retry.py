import pytest

from app.llm.base import LLMError
from app.llm.retry import RetryingLLM


class FlakyLLM:
    """Fails with the given errors first, then answers."""

    def __init__(self, errors: list[LLMError]) -> None:
        self._errors = list(errors)
        self.calls = 0

    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        self.calls += 1
        if self._errors:
            raise self._errors.pop(0)
        return "ok"


async def test_temporary_errors_are_retried():
    inner = FlakyLLM([LLMError("503", transient=True), LLMError("503", transient=True)])
    assert await RetryingLLM(inner, base_delay=0).complete("p") == "ok"
    assert inner.calls == 3


async def test_permanent_errors_fail_immediately():
    inner = FlakyLLM([LLMError("bad api key")])
    with pytest.raises(LLMError):
        await RetryingLLM(inner, base_delay=0).complete("p")
    assert inner.calls == 1


async def test_gives_up_after_max_attempts():
    inner = FlakyLLM([LLMError("503", transient=True)] * 10)
    with pytest.raises(LLMError):
        await RetryingLLM(inner, max_attempts=3, base_delay=0).complete("p")
    assert inner.calls == 3
