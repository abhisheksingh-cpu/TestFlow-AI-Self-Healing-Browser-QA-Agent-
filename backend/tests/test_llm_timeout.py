import asyncio

import pytest

from app.agent.parser import get_next_action
from app.llm.base import LLMError
from app.llm.fake import FakeLLM
from app.llm.fallback import FallbackLLM
from app.llm.retry import RetryingLLM
from app.llm.timeout import TimeoutLLM
from tests.fakes import CLICK_1, make_obs


class TransientDownLLM:
    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        self.calls += 1
        await asyncio.sleep(0.01)
        raise LLMError("503 overloaded", transient=True)


async def test_a_hung_model_becomes_an_error_that_is_not_retried():
    with pytest.raises(LLMError) as info:
        await TimeoutLLM(FakeLLM(["x"], delay=5), 0.05).complete("p")
    assert info.value.transient is False


async def test_a_hung_main_model_hands_over_to_the_fallback_model():
    main = RetryingLLM(TimeoutLLM(FakeLLM(["x"], delay=5), 0.05), base_delay=0)
    assert await FallbackLLM(main, FakeLLM(["from backup"])).complete("p") == "from backup"


async def test_fallback_finishes_inside_the_parser_timeout_after_primary_retries(monkeypatch):
    # Deterministic backoff keeps this test fast and proves the parser timeout includes fallback time.
    monkeypatch.setattr("app.llm.retry.random.uniform", lambda _low, _high: 0.0)
    primary_client = TransientDownLLM()
    primary = RetryingLLM(
        TimeoutLLM(primary_client, 0.05),
        max_attempts=2,
        base_delay=0.01,
    )
    llm = FallbackLLM(primary, FakeLLM([CLICK_1], delay=0.01))

    action = await get_next_action(
        "p",
        make_obs("Sign up"),
        llm,
        llm_timeout=0.1,
    )

    assert action.element_ref == 1
    assert primary_client.calls == 2


async def test_a_fast_model_is_unaffected():
    assert await TimeoutLLM(FakeLLM(["fine"]), 5).complete("p") == "fine"
