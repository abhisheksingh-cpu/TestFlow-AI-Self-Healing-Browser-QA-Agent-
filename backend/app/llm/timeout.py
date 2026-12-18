"""Limit how long ONE model call may take.

A model that hangs never returns an error, so without this the whole run just waits. With it, the
hang becomes an error that the fallback model can take over. The error is NOT marked temporary:
retrying the same hung model would only wait again.
"""

import asyncio

from app.llm.base import LLMClient, LLMError


class TimeoutLLM:
    def __init__(self, inner: LLMClient, seconds: float) -> None:
        self._inner = inner
        self._seconds = seconds

    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        try:
            return await asyncio.wait_for(self._inner.complete(prompt, image_png), self._seconds)
        except TimeoutError as exc:
            raise LLMError(f"The model did not answer within {self._seconds:g}s", transient=False) from exc
