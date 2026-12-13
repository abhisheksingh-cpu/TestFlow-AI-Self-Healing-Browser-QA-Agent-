"""Choose the agent engine. The graph engine is imported only when asked for."""

from collections.abc import Awaitable, Callable
from typing import Any

from app.agent.approval import ApprovalGate
from app.agent.loop import Agent, Recorder
from app.cache import Cache
from app.config import Settings
from app.llm.base import LLMClient
from app.observability import Tracer


async def _ignore_status(status: str) -> None:
    return None


def build_agent(
    *,
    engine: str,
    llm: LLMClient,
    cache: Cache | None,
    settings: Settings,
    recorder: Recorder,
    run_id: str = "",
    gate: ApprovalGate | None = None,
    on_status: Callable[[str], Awaitable[None]] | None = None,
    tracer: Tracer | None = None,
    checkpointer: Any | None = None,
) -> Agent:
    if engine == "graph":
        from app.agent.graph import GraphAgent  # lazy: needs the langgraph package

        return GraphAgent(
            llm=llm,
            cache=cache,
            settings=settings,
            recorder=recorder,
            run_id=run_id,
            gate=gate or ApprovalGate(),
            on_status=on_status or _ignore_status,
            tracer=tracer or Tracer(),
            checkpointer=checkpointer,
        )
    return Agent(
        llm=llm, cache=cache, settings=settings, recorder=recorder,
        gate=gate, run_id=run_id, on_status=on_status,
    )
