import pytest

from app.llm.base import LLMError
from app.llm.fake import FakeLLM
from app.llm.fallback import FallbackLLM
from app.llm.retry import RetryingLLM
from app.llm.timeout import TimeoutLLM


async def test_a_hung_model_becomes_an_error_that_is_not_retried():
    with pytest.raises(LLMError) as info:
        await TimeoutLLM(FakeLLM(["x"], delay=5), 0.05).complete("p")
    assert info.value.transient is False


async def test_a_hung_main_model_hands_over_to_the_fallback_model():
    main = RetryingLLM(TimeoutLLM(FakeLLM(["x"], delay=5), 0.05), base_delay=0)
    assert await FallbackLLM(main, FakeLLM(["from backup"])).complete("p") == "from backup"


async def test_a_fast_model_is_unaffected():
    assert await TimeoutLLM(FakeLLM(["fine"]), 5).complete("p") == "fine"
