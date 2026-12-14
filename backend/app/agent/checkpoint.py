"""LangGraph checkpointer: saves the agent's state after every node.

Memory saver: state lives in RAM. SQLite saver: state survives restarts (inspect or replay a run).
Limit to remember: the live browser page cannot be saved, so a run cannot resume after a restart.
"""

from contextlib import AsyncExitStack
from typing import Any

from app.config import Settings


async def open_checkpointer(settings: Settings, stack: AsyncExitStack) -> Any | None:
    if settings.agent_engine != "graph":
        return None
    try:
        if settings.checkpoint_db:
            from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

            return await stack.enter_async_context(AsyncSqliteSaver.from_conn_string(settings.checkpoint_db))
        from langgraph.checkpoint.memory import MemorySaver

        return MemorySaver()
    except ImportError as exc:
        raise RuntimeError(
            f"AGENT_ENGINE=graph needs extra packages: pip install -r requirements-week2.txt ({exc})"
        ) from exc
