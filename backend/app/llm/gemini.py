import asyncio
import logging
import time

from google import genai
from google.genai import types

from app.llm.base import LLMError
from app.observability import record_usage

log = logging.getLogger(__name__)

TRANSIENT_CODES = {429, 500, 502, 503, 504}
DAILY_QUOTA_MARKERS = (
    "perday",
    "per_day",
    "requests per day",
    "daily quota",
    "daily request limit",
    "generaterequestsperday",
)


def _is_daily_quota(exc: Exception) -> bool:
    """Recognize hard daily caps across Google SDK exception representations."""
    message = str(exc).lower()
    has_daily_marker = any(marker in message for marker in DAILY_QUOTA_MARKERS)
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    return has_daily_marker and (code in (None, 429, "429") or "resource_exhausted" in message)


def _is_transient(exc: Exception) -> bool:
    if _is_daily_quota(exc):
        return False
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    return code in TRANSIENT_CODES or str(code) in {str(value) for value in TRANSIENT_CODES}


class GeminiClient:
    def __init__(self, api_key: str, model: str) -> None:
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=35_000),
        )
        self._model = model

    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        contents: list = [prompt]
        if image_png:
            contents.append(types.Part.from_bytes(data=image_png, mime_type="image/png"))

        started = time.monotonic()
        log.info(
            "Gemini request started: model=%s prompt_chars=%d image_bytes=%d",
            self._model,
            len(prompt),
            len(image_png) if image_png else 0,
        )

        try:
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.2,
                ),
            )
        except asyncio.CancelledError:
            log.warning(
                "Gemini request cancelled: model=%s elapsed=%.1fs",
                self._model,
                time.monotonic() - started,
            )
            raise
        except Exception as exc:
            daily_quota = _is_daily_quota(exc)
            log.warning(
                "Gemini request failed: model=%s elapsed=%.1fs error_type=%s daily_quota=%s",
                self._model,
                time.monotonic() - started,
                type(exc).__name__,
                daily_quota,
            )
            raise LLMError(
                f"Gemini request failed: {exc}",
                transient=_is_transient(exc),
                quota_exhausted=daily_quota,
            ) from exc

        log.info(
            "Gemini response received: model=%s elapsed=%.1fs",
            self._model,
            time.monotonic() - started,
        )

        usage = getattr(response, "usage_metadata", None)
        if usage is not None:
            record_usage(
                getattr(usage, "prompt_token_count", 0) or 0,
                getattr(usage, "candidates_token_count", 0) or 0,
            )

        if not response.text:
            raise LLMError("Gemini returned an empty reply")

        return response.text
