"""Google Gemini adapter (free tier friendly, supports images)."""

from google import genai
from google.genai import types

from app.llm.base import LLMError
from app.observability import record_usage

TRANSIENT_CODES = {429, 500, 502, 503, 504}  # rate limit, overload, server hiccups


def _is_transient(exc: Exception) -> bool:
    code = getattr(exc, "code", None)
    if code == 429 and "PerDay" in str(exc):
        return False  # a DAILY quota will not recover in a few seconds, so retrying only wastes time
    return code in TRANSIENT_CODES


class GeminiClient:
    def __init__(self, api_key: str, model: str) -> None:
        self._client = genai.Client(api_key=api_key)
        self._model = model

    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        contents: list = [prompt]
        if image_png:
            contents.append(types.Part.from_bytes(data=image_png, mime_type="image/png"))
        try:
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",  # ask for JSON only
                    temperature=0.2,  # low = more consistent actions
                ),
            )
        except Exception as exc:  # SDK raises many types; normalise at the boundary
            raise LLMError(f"Gemini request failed: {exc}", transient=_is_transient(exc)) from exc
        usage = getattr(response, "usage_metadata", None)
        if usage is not None:
            record_usage(
                getattr(usage, "prompt_token_count", 0) or 0,
                getattr(usage, "candidates_token_count", 0) or 0,
            )
        if not response.text:
            raise LLMError("Gemini returned an empty reply")
        return response.text
