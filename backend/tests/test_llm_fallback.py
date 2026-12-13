import pytest

from app.llm.base import LLMError
from app.llm.fake import FakeLLM
from app.llm.fallback import FallbackLLM


class DownLLM:
    def __init__(self, error: LLMError | None = None) -> None:
        self.error = error or LLMError("503 overloaded", transient=True)
        self.calls = 0

    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        self.calls += 1
        raise self.error


async def test_uses_the_main_model_when_it_works():
    backup = FakeLLM([])
    assert await FallbackLLM(FakeLLM(["main"]), backup).complete("p") == "main"
    assert backup.prompts == []


async def test_switches_to_the_fallback_model_when_the_main_one_fails():
    assert await FallbackLLM(DownLLM(), FakeLLM(["from backup"])).complete("p") == "from backup"


async def test_reports_both_errors_when_both_fail():
    with pytest.raises(LLMError, match="Both models failed"):
        await FallbackLLM(DownLLM(), DownLLM()).complete("p")


async def test_daily_quota_disables_primary_for_following_calls():
    primary = DownLLM(LLMError("daily request quota exceeded", quota_exhausted=True))
    fallback = FakeLLM(["first fallback", "second fallback"])
    llm = FallbackLLM(primary, fallback, quota_cooldown_seconds=3600)

    assert await llm.complete("first") == "first fallback"
    assert await llm.complete("second") == "second fallback"
    assert primary.calls == 1
    assert fallback.prompts == ["first", "second"]
