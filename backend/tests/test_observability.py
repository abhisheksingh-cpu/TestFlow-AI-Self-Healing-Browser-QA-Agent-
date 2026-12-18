from types import SimpleNamespace

from app.observability import (
    LangfuseTracer,
    Tracer,
    current_metrics,
    metrics_fields,
    record_call,
    record_usage,
    start_metrics,
)


def prices(inp=0.0, out=0.0):
    return SimpleNamespace(llm_cost_per_1m_input=inp, llm_cost_per_1m_output=out)


def test_metrics_accumulate_for_the_current_run():
    metrics = start_metrics()
    record_call(1.5)
    record_call(0.5)
    record_usage(100, 20)
    assert (metrics.llm_calls, metrics.llm_seconds, metrics.input_tokens, metrics.output_tokens) == (2, 2.0, 100, 20)
    assert current_metrics() is metrics


def test_cost_is_only_estimated_when_prices_are_set():
    start_metrics()
    record_usage(1_000_000, 500_000)
    assert metrics_fields(prices())["est_cost_usd"] is None
    assert metrics_fields(prices(0.10, 0.40))["est_cost_usd"] == 0.30


def test_noop_tracer_works_as_a_context_manager():
    with Tracer().span("x", metadata={"a": 1}) as span:
        span.update(output="fine")
    with Tracer().generation("y", model="m", input="p") as generation:
        generation.update(usage_details={"input": 1})


class ExplodingClient:
    def start_as_current_span(self, **kwargs):
        raise RuntimeError("langfuse is down")

    start_as_current_generation = start_as_current_span


def test_a_broken_tracing_backend_never_breaks_the_run():
    tracer = LangfuseTracer(ExplodingClient())
    with tracer.span("run") as span:
        span.update(output="still works")
    with tracer.generation("decide") as generation:
        generation.update(output={})
    tracer.close()


class ModernLangfuseClient:
    def __init__(self):
        self.calls = []

    def start_as_current_observation(self, **kwargs):
        from contextlib import nullcontext
        self.calls.append(kwargs)
        return nullcontext(SimpleNamespace(update=lambda **fields: None))

    def flush(self):
        pass


def test_langfuse_v3_uses_unified_observation_api_for_spans_and_generations():
    client = ModernLangfuseClient()
    tracer = LangfuseTracer(client)

    with tracer.span("observe", metadata={"step": 1}) as span:
        span.update(output="page")
    with tracer.generation("decide", model="gemini") as generation:
        generation.update(output={"action": "click"})

    assert client.calls == [
        {"as_type": "span", "name": "observe", "metadata": {"step": 1}},
        {"as_type": "generation", "name": "decide", "model": "gemini"},
    ]
    tracer.close()
