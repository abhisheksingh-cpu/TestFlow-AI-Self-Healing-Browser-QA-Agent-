"""Provider fallback with a cooldown for hard quota exhaustion."""

import asyncio
import logging
import time

from app.llm.base import LLMClient, LLMError

log = logging.getLogger(__name__)


class FallbackLLM:
    def __init__(
        self,
        primary: LLMClient,
        secondary: LLMClient,
        *,
        quota_cooldown_seconds: float = 86_400,
    ) -> None:
        self._primary = primary
        self._secondary = secondary
        self._quota_cooldown_seconds = max(0.0, quota_cooldown_seconds)
        self._primary_disabled_until = 0.0
        self._state_lock = asyncio.Lock()

    async def _primary_is_disabled(self) -> bool:
        async with self._state_lock:
            return time.monotonic() < self._primary_disabled_until

    async def _disable_primary_for_quota(self) -> None:
        async with self._state_lock:
            self._primary_disabled_until = max(
                self._primary_disabled_until,
                time.monotonic() + self._quota_cooldown_seconds,
            )

    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        primary_disabled = await self._primary_is_disabled()
        first: LLMError | None = None

        if not primary_disabled:
            try:
                return await self._primary.complete(prompt, image_png)
            except LLMError as exc:
                first = exc
                if exc.quota_exhausted:
                    await self._disable_primary_for_quota()
                    log.warning(
                        "Primary model quota exhausted; routing to fallback for up to %.0f seconds",
                        self._quota_cooldown_seconds,
                    )
                else:
                    log.warning("Main model failed, trying the fallback model: %.150s", exc)
        else:
            log.debug("Primary model remains in quota cooldown; using fallback directly")

        try:
            return await self._secondary.complete(prompt, image_png)
        except LLMError as second:
            if first is None:
                raise
            raise LLMError(
                f"Both models failed. Main: {str(first)[:200]} | Fallback: {str(second)[:200]}",
                transient=second.transient,
                quota_exhausted=first.quota_exhausted or second.quota_exhausted,
            ) from second
