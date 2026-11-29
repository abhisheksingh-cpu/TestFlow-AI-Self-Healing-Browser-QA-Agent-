"""Counts LLM calls and time spent waiting, for the run's metrics."""

import time

from app.llm.base import LLMClient
from app.observability import record_call


class MeteredLLM:
    def __init__(self, inner: LLMClient) -> None:
        self._inner = inner

    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        start = time.monotonic()
        try:
            return await self._inner.complete(prompt, image_png)
        finally:  # failed attempts count too: they still cost time
            record_call(time.monotonic() - start)
