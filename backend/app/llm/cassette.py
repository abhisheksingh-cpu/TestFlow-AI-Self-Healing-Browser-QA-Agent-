import asyncio
import hashlib
import json
import logging
import os
import tempfile
from pathlib import Path

from app.llm.base import LLMClient, LLMError

log = logging.getLogger(__name__)


def _key(prompt: str, image_png: bytes | None) -> str:
    return hashlib.sha256(prompt.encode() + (image_png or b"")).hexdigest()


def _dump_miss(key: str, prompt: str) -> str | None:
    """Save the prompt that missed so the cause can be diagnosed. Never raises."""
    try:
        directory = Path(os.environ.get("CASSETTE_MISS_DIR") or Path(tempfile.gettempdir()) / "cassette_misses")
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f"{key[:12]}.txt"
        target.write_text(prompt, encoding="utf-8")
        return str(target)
    except OSError:
        return None


class CassetteLLM:
    def __init__(
        self, inner: LLMClient | None, path: Path | str, mode: str = "auto", replay_delay: float = 0.0
    ) -> None:
        if mode not in {"auto", "record", "replay"}:
            raise ValueError(f"Unknown cassette mode: {mode}")
        self._inner = inner
        self._path = Path(path)
        self._mode = mode
        self._replay_delay = replay_delay
        self._write_disabled = False
        self._data: dict[str, str] = json.loads(self._path.read_text(encoding="utf-8")) if self._path.exists() else {}

    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        key = _key(prompt, image_png)
        if key in self._data and self._mode != "record":
            if self._replay_delay:
                await asyncio.sleep(self._replay_delay)
            return self._data[key]
        if self._mode == "replay" or self._inner is None:
            dumped = _dump_miss(key, prompt)
            detail = (
                f"key={key[:12]}, prompt_chars={len(prompt)}, has_image={image_png is not None}, "
                f"entries={len(self._data)}, prompt_saved_to={dumped}"
            )
            log.warning("Cassette miss (%s)", detail)
            raise LLMError(f"Cassette miss: no recorded reply for this prompt ({detail})")
        reply = await self._inner.complete(prompt, image_png)
        self._data[key] = reply
        if not self._write_disabled:
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                self._path.write_text(json.dumps(self._data, indent=1), encoding="utf-8")
            except OSError as exc:
                # Keep the valid provider reply and in-memory cache; stop repeatedly writing
                # to a known read-only or ephemeral path on every subsequent model call.
                self._write_disabled = True
                log.warning(
                    "LLM cassette disk recording disabled after write failure at %s (%s)",
                    self._path,
                    type(exc).__name__,
                )
        return reply
