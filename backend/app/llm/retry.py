"""Retry temporary LLM failures (503 overload, 429 rate limit) with growing waits."""

import asyncio
import logging
import random

from app.llm.base import LLMClient, LLMError

log = logging.getLogger(__name__)


class RetryingLLM:
    """Wraps any LLMClient. Same interface, so the agent does not know it is there."""

    def __init__(self, inner: LLMClient, max_attempts: int = 4, base_delay: float = 2.0) -> None:
        self._inner = inner
        self._max_attempts = max_attempts
        self._base_delay = base_delay

    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        for attempt in range(1, self._max_attempts + 1):
            try:
                return await self._inner.complete(prompt, image_png)
            except LLMError as exc:
                if not exc.transient or attempt == self._max_attempts:
                    raise  # permanent error (bad key, bad model) or out of attempts
                # exponential backoff: 2s, 4s, 8s ... plus up to 1s of random jitter
                delay = self._base_delay * 2 ** (attempt - 1) + random.uniform(0, 1)
                log.warning("LLM busy (attempt %d/%d), retrying in %.1fs", attempt, self._max_attempts, delay)
                await asyncio.sleep(delay)
        raise LLMError("unreachable")  # keeps type checkers happy
