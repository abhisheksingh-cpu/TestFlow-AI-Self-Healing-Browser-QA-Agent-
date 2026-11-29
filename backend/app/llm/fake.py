"""Scripted LLM for tests: returns prepared replies in order and records the prompts it saw."""

import asyncio

from app.llm.base import LLMError


class FakeLLM:
    def __init__(self, replies: list[str], delay: float = 0.0) -> None:
        self._replies = list(replies)
        self._delay = delay
        self.prompts: list[str] = []

    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        self.prompts.append(prompt)
        await asyncio.sleep(self._delay)  # simulates network time without blocking
        if not self._replies:
            raise LLMError("FakeLLM has no replies left")
        return self._replies.pop(0)
