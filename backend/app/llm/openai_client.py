"""OpenAI adapter (JSON mode, supports images)."""

import base64

from openai import AsyncOpenAI

from app.llm.base import LLMError
from app.observability import record_usage

TRANSIENT_CODES = {429, 500, 502, 503, 504}
NETWORK_ERRORS = {"APIConnectionError", "APITimeoutError"}


class OpenAIClient:
    def __init__(self, api_key: str, model: str) -> None:
        self._client = AsyncOpenAI(api_key=api_key)
        self._model = model

    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        content: list[dict] = [{"type": "text", "text": prompt}]
        if image_png:
            b64 = base64.b64encode(image_png).decode()
            content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
        try:
            response = await self._client.chat.completions.create(
                model=self._model,
                messages=[{"role": "user", "content": content}],
                response_format={"type": "json_object"},
                temperature=0.2,
            )
        except Exception as exc:  # normalise SDK errors at the boundary
            transient = getattr(exc, "status_code", None) in TRANSIENT_CODES or type(exc).__name__ in NETWORK_ERRORS
            raise LLMError(f"OpenAI request failed: {exc}", transient=transient) from exc
        if response.usage is not None:
            record_usage(response.usage.prompt_tokens or 0, response.usage.completion_tokens or 0)
        text = response.choices[0].message.content
        if not text:
            raise LLMError("OpenAI returned an empty reply")
        return text
