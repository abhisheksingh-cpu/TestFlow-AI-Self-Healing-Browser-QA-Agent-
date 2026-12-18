"""Run metrics (always on) and Langfuse tracing (optional, can never break a run).

Metrics use a ContextVar: each run is its own asyncio task, so each run gets its own counters,
and code deep inside (the LLM adapters) can add to them without being passed anything.
"""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)


@dataclass
class RunMetrics:
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    llm_seconds: float = 0.0
    action_intents: int = 0
    action_succeeded: int = 0
    action_not_sent: int = 0
    action_unknown: int = 0
    action_probe_fallbacks: int = 0


_current: ContextVar[RunMetrics | None] = ContextVar("run_metrics", default=None)


def start_metrics() -> RunMetrics:
    """Begin counting for the current run (call once at the start of a run's task)."""
    metrics = RunMetrics()
    _current.set(metrics)
    return metrics


def current_metrics() -> RunMetrics | None:
    return _current.get()


def record_call(seconds: float) -> None:
    metrics = _current.get()
    if metrics is not None:
        metrics.llm_calls += 1
        metrics.llm_seconds += seconds


def record_usage(input_tokens: int, output_tokens: int) -> None:
    metrics = _current.get()
    if metrics is not None:
        metrics.input_tokens += input_tokens
        metrics.output_tokens += output_tokens


def record_action_journal(outcome: str) -> None:
    metrics = _current.get()
    if metrics is None:
        return
    if outcome == "intent":
        metrics.action_intents += 1
    elif outcome == "succeeded":
        metrics.action_succeeded += 1
    elif outcome == "not_sent":
        metrics.action_not_sent += 1
    elif outcome == "unknown":
        metrics.action_unknown += 1
    elif outcome == "probe_fallback":
        metrics.action_probe_fallbacks += 1


def metrics_fields(settings: Any) -> dict:
    """Metric fields for an Outcome. Cost is only estimated if prices are configured."""
    m = _current.get() or RunMetrics()
    cost = None
    if settings.llm_cost_per_1m_input or settings.llm_cost_per_1m_output:
        cost = round(
            (m.input_tokens * settings.llm_cost_per_1m_input + m.output_tokens * settings.llm_cost_per_1m_output)
            / 1_000_000,
            6,
        )
    return {
        "llm_calls": m.llm_calls,
        "input_tokens": m.input_tokens,
        "output_tokens": m.output_tokens,
        "llm_seconds": round(m.llm_seconds, 2),
        "action_intents": m.action_intents,
        "action_succeeded": m.action_succeeded,
        "action_not_sent": m.action_not_sent,
        "action_unknown": m.action_unknown,
        "action_probe_fallbacks": m.action_probe_fallbacks,
        "est_cost_usd": cost,
    }


class _NoopSpan:
    def update(self, **kwargs: Any) -> None:
        pass


class _Span:
    """Wraps a Langfuse span so a tracing problem never reaches the agent."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def update(self, **kwargs: Any) -> None:
        try:
            self._inner.update(**kwargs)
        except Exception:
            log.debug("Tracing update failed", exc_info=True)


class Tracer:
    """Does nothing by default. LangfuseTracer overrides _open to send real traces."""

    def span(self, name: str, **attrs: Any):
        return self._ctx("span", name, attrs)

    def generation(self, name: str, **attrs: Any):
        return self._ctx("generation", name, attrs)

    def _open(self, kind: str, name: str, attrs: dict) -> Any:
        return None

    def close(self) -> None:
        pass

    @contextmanager
    def _ctx(self, kind: str, name: str, attrs: dict) -> Iterator[Any]:
        manager = None
        inner = None
        try:
            manager = self._open(kind, name, attrs)
            inner = manager.__enter__() if manager is not None else None
        except Exception:
            log.warning("Could not open trace span '%s'", name, exc_info=True)
            manager = None
        try:
            yield _Span(inner) if inner is not None else _NoopSpan()
        finally:
            if manager is not None:
                try:
                    manager.__exit__(None, None, None)
                except Exception:
                    log.debug("Could not close trace span '%s'", name, exc_info=True)


class LangfuseTracer(Tracer):
    def __init__(self, client: Any) -> None:
        self._client = client

    def _open(self, kind: str, name: str, attrs: dict) -> Any:
        # Langfuse SDK v3 unified spans and generations under
        # start_as_current_observation(as_type=...). Keep the legacy methods
        # as a compatibility fallback for older SDK releases.
        start_observation = getattr(self._client, "start_as_current_observation", None)
        if callable(start_observation):
            return start_observation(as_type=kind, name=name, **attrs)
        if kind == "generation":
            return self._client.start_as_current_generation(name=name, **attrs)
        return self._client.start_as_current_span(name=name, **attrs)

    def close(self) -> None:
        try:
            self._client.flush()  # send anything still buffered before the process exits
        except Exception:
            log.debug("Langfuse flush failed", exc_info=True)


def build_tracer(settings: Any) -> Tracer:
    if not (settings.langfuse_public_key and settings.langfuse_secret_key):
        return Tracer()
    try:
        from langfuse import Langfuse, get_client

        Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,
            host=settings.langfuse_host,
        )
        return LangfuseTracer(get_client())
    except Exception as exc:  # missing package, wrong SDK version, bad keys...
        log.warning("Langfuse tracing disabled: %s", exc)
        return Tracer()
