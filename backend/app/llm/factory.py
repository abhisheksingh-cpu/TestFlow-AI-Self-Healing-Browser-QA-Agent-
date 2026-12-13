"""Pick the provider named in settings. Imports are lazy so unused SDKs are never loaded."""

from app.config import Settings
from app.llm.base import LLMClient
from app.llm.cassette import CassetteLLM
from app.llm.fallback import FallbackLLM
from app.llm.metered import MeteredLLM
from app.llm.retry import RetryingLLM
from app.llm.timeout import TimeoutLLM


def _wrap(client: LLMClient, settings: Settings) -> LLMClient:
    # Keep each provider's retry budget short enough that the fallback gets a real chance.
    return RetryingLLM(
        TimeoutLLM(MeteredLLM(client), settings.llm_call_timeout_seconds),
        max_attempts=2,
        base_delay=1.0,
    )


def _gemini(settings: Settings, model: str) -> LLMClient:
    from app.llm.gemini import GeminiClient

    return _wrap(GeminiClient(settings.gemini_api_key, model), settings)


def _build_provider(settings: Settings) -> LLMClient:
    if settings.llm_provider == "gemini":
        if not settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is not set (see .env.example)")
        primary = _gemini(settings, settings.gemini_model)
        backup = settings.gemini_fallback_model
        if backup and backup != settings.gemini_model:
            return FallbackLLM(
                primary,
                _gemini(settings, backup),
                quota_cooldown_seconds=settings.llm_quota_cooldown_seconds,
            )
        return primary
    if not settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY is not set (see .env.example)")
    from app.llm.openai_client import OpenAIClient

    return _wrap(OpenAIClient(settings.openai_api_key, settings.openai_model), settings)


def build_llm(settings: Settings) -> LLMClient:
    """The real provider, optionally behind a cassette of recorded answers (no API key needed to replay)."""
    if not settings.llm_cassette_path:
        return _build_provider(settings)
    replay_only = settings.llm_cassette_mode == "replay"
    return CassetteLLM(
        None if replay_only else _build_provider(settings),
        settings.llm_cassette_path,
        settings.llm_cassette_mode,
        replay_delay=settings.llm_replay_delay_seconds,
    )
