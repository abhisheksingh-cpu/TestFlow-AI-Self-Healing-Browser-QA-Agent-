import asyncio
import logging
import re
import time

import httpx
from google import genai
from google.genai import types

from app.llm.base import LLMError
from app.observability import record_usage

log = logging.getLogger(__name__)

TRANSIENT_CODES = {429, 500, 502, 503, 504}
TRANSIENT_TRANSPORT_ERRORS = (
    httpx.TimeoutException,
    httpx.NetworkError,
    httpx.RemoteProtocolError,
)
DAILY_QUOTA_MARKERS = (
    "perday",
    "per_day",
    "requests per day",
    "daily quota",
    "daily request limit",
    "generaterequestsperday",
)


def _status_code(exc: Exception) -> int | None:
    """Read HTTP status from SDK attributes or its rendered error message."""
    for attribute in ("code", "status_code"):
        value = getattr(exc, attribute, None)
        try:
            if value is not None:
                return int(value)
        except (TypeError, ValueError):
            pass

    # Google SDK versions differ: some expose code=503, while others only
    # include "503 UNAVAILABLE" in the exception text.
    match = re.search(r"(?<!\\d)(429|500|502|503|504)(?!\\d)", str(exc))
    return int(match.group(1)) if match else None


def _is_daily_quota(exc: Exception) -> bool:
    """Recognize hard daily caps across Google SDK exception representations."""
    message = str(exc).lower()
    has_daily_marker = any(marker in message for marker in DAILY_QUOTA_MARKERS)
    code = _status_code(exc)
    return has_daily_marker and (code in (None, 429) or "resource_exhausted" in message)


def _is_transient(exc: Exception) -> bool:
    if _is_daily_quota(exc):
        return False
    # Gemini's HTTP transport can fail before an HTTP response exists. These
    # errors have no status code (for example httpx.RemoteProtocolError), but
    # are safe to retry with the same bounded backoff as 5xx responses.
    if isinstance(exc, TRANSIENT_TRANSPORT_ERRORS):
        return True
    return _status_code(exc) in TRANSIENT_CODES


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
            status_code = _status_code(exc)
            transient = _is_transient(exc)
            log.warning(
                "Gemini request failed: model=%s elapsed=%.1fs error_type=%s status_code=%s daily_quota=%s transient=%s",
                self._model,
                time.monotonic() - started,
                type(exc).__name__,
                status_code,
                daily_quota,
                transient,
            )
            raise LLMError(
                f"Gemini request failed: {exc}",
                transient=transient,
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
