"""If the main model keeps failing (overloaded, daily quota used up), try a second model.

Each model has its own overload spikes and its own free daily quota, so a second model often
works when the first one does not.
"""

import logging

from app.llm.base import LLMClient, LLMError

log = logging.getLogger(__name__)


class FallbackLLM:
    def __init__(self, primary: LLMClient, secondary: LLMClient) -> None:
        self._primary = primary
        self._secondary = secondary

    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        try:
            return await self._primary.complete(prompt, image_png)
        except LLMError as first:
            log.warning("Main model failed, trying the fallback model: %.150s", first)
            try:
                return await self._secondary.complete(prompt, image_png)
            except LLMError as second:
                raise LLMError(
                    f"Both models failed. Main: {str(first)[:200]} | Fallback: {str(second)[:200]}",
                    transient=second.transient,
                ) from second
