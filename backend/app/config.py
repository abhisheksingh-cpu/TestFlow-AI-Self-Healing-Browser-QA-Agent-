"""Application settings, loaded from environment variables or a .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "TestFlow AI"

    # Storage: SQLite works with zero setup; use Postgres (Supabase/Neon) in production.
    database_url: str = "sqlite+aiosqlite:///./data/testflow.db"
    redis_url: str = ""  # empty = in-memory cache (fine for one process)
    data_dir: Path = Path("./data")  # screenshots are stored here

    # LLM
    llm_provider: Literal["gemini", "openai"] = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    gemini_fallback_model: str = ""  # optional second model, used when the main one keeps failing
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    use_vision: bool = True
    llm_timeout_seconds: int = 150  # covers bounded primary retries, fallback retries, and backoff
    llm_call_timeout_seconds: int = 25  # maximum time for one provider attempt
    llm_cache_ttl_seconds: int = 3600
    llm_quota_cooldown_seconds: int = 86400  # bypass a provider after a hard daily quota response

    # Browser
    headless: bool = True
    browser_engine: Literal["chromium", "firefox", "webkit"] = "chromium"
    browser_channel: str = ""  # "" = bundled Chromium; "msedge" or "chrome" = a browser installed on the PC
    page_timeout_ms: int = 15000
    action_timeout_ms: int = 3000
    max_elements: int = 40

    # Agent limits (a run must always terminate)
    max_steps_default: int = 10
    max_actions_per_call: int = 1  # 1 = one action per AI request; 4 = fewer requests per run
    run_timeout_seconds: int = 180
    max_heal_attempts: int = 2
    max_concurrent_runs: int = 1
    queued_v1_dispatch_enabled: bool = False  # opt-in until the worker canary is approved
    queued_v1_poll_interval_seconds: float = 2.0
    queued_v1_claim_limit: int = 20
    pagination_enabled: bool = False  # opt-in production pagination; disabled until graph integration is deployed

    # Week 2: agent engine, human approval, tracing, cost
    agent_engine: Literal["loop", "graph"] = "loop"  # "graph" = LangGraph version
    require_approval: bool = False  # pause before risky clicks (graph engine only)
    risky_words: str = "place order,confirm order,submit order,checkout,pay,payment,buy now,purchase,post,publish,send,message,transfer,withdraw,delete,remove,cancel subscription"
    approval_timeout_seconds: int = 300
    checkpoint_db: str = ""  # SQLite file for LangGraph checkpoints; empty = in memory
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"
    llm_cost_per_1m_input: float = 0.0  # fill from your provider's price list; 0 = unknown
    llm_cost_per_1m_output: float = 0.0

    # Public demo mode (free hosting): only built-in scenarios run, and AI answers can be replayed
    demo_mode: bool = False
    demo_base_url: str = "http://localhost:7860/demo-shop/"  # where the browser opens the practice shop
    static_dir: str = ""  # the built dashboard (static files), served at /
    demo_site_dir: str = ""  # the practice shop, served at /demo-shop
    llm_cassette_path: str = ""  # recorded AI answers
    llm_cassette_mode: Literal["auto", "record", "replay"] = "auto"
    llm_replay_delay_seconds: float = 0.0  # pause before a replayed answer, so replays feel like real thinking
    browser_no_sandbox: bool = False  # needed inside most containers

    # Security and API
    allow_private_urls: bool = False
    allowed_domains: str = ""  # comma separated, extra domains on top of the start domain
    cors_origins: str = "http://localhost:3000"
    rate_limit_per_minute: int = 10
    api_key: str = ""

    # Transactional email (Resend). Empty values preserve manual-token invitations.
    resend_api_key: str = ""
    email_from: str = ""
    app_base_url: str = ""

    @property
    def allowed_domain_set(self) -> set[str]:
        return {d.strip().lower() for d in self.allowed_domains.split(",") if d.strip()}

    @property
    def risky_word_list(self) -> list[str]:
        return [w.strip().lower() for w in self.risky_words.split(",") if w.strip()]

    @property
    def active_model(self) -> str:
        return self.gemini_model if self.llm_provider == "gemini" else self.openai_model

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    """Cached so every import shares one Settings object."""
    return Settings()
