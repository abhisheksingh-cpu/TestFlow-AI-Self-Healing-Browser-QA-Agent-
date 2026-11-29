import pytest

from app.llm.base import LLMError
from app.llm.fake import FakeLLM
from app.llm.fallback import FallbackLLM


class DownLLM:
    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        raise LLMError("503 overloaded", transient=True)


async def test_uses_the_main_model_when_it_works():
    backup = FakeLLM([])
    assert await FallbackLLM(FakeLLM(["main"]), backup).complete("p") == "main"
    assert backup.prompts == []


async def test_switches_to_the_fallback_model_when_the_main_one_fails():
    assert await FallbackLLM(DownLLM(), FakeLLM(["from backup"])).complete("p") == "from backup"


async def test_reports_both_errors_when_both_fail():
    with pytest.raises(LLMError, match="Both models failed"):
        await FallbackLLM(DownLLM(), DownLLM()).complete("p")
