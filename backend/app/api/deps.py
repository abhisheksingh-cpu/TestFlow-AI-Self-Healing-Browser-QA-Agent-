"""FastAPI dependencies: shared objects live on app.state and are fetched here."""

from fastapi import HTTPException, Request

from app.agent.approval import ApprovalGate
from app.db.repository import RunRepository
from app.runner import RunManager
from app.suite_runner import SuiteRunManager


def get_repo(request: Request) -> RunRepository:
    return request.app.state.repo


def get_manager(request: Request) -> RunManager:
    return request.app.state.manager


def get_suite_manager(request: Request) -> SuiteRunManager:
    return request.app.state.suite_manager


def get_gate(request: Request) -> ApprovalGate:
    return request.app.state.gate


async def rate_limit(request: Request) -> None:
    """Fixed-window limit per client IP (behind a proxy, configure it to pass the real IP)."""
    settings = request.app.state.settings
    ip = request.client.host if request.client else "unknown"
    count = await request.app.state.cache.incr(f"rl:runs:{ip}", 60)
    if count > settings.rate_limit_per_minute:
        raise HTTPException(
            status_code=429,
            detail="Too many runs started. Try again in a minute.",
            headers={"Retry-After": "60"},
        )
