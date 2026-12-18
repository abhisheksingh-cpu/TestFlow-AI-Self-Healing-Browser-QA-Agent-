"""Human-in-the-loop: pause before a risky action until a person approves or rejects it."""

import asyncio


def is_risky(label: str, words: list[str]) -> bool:
    """True if the element's visible text contains any risky word (case-insensitive)."""
    text = label.lower()
    return any(word in text for word in words)


class ApprovalGate:
    """One pending question per run. The agent waits on it; an API call answers it."""

    def __init__(self) -> None:
        self._pending: dict[str, tuple[dict, asyncio.Future[bool]]] = {}
        self._credential_pending: dict[str, tuple[dict, asyncio.Future[dict[str, str]]]] = {}

    async def request(self, run_id: str, info: dict, timeout: float) -> bool:
        """Wait for a human answer. No answer within the timeout counts as 'no'."""
        future: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._pending[run_id] = (info, future)
        try:
            return await asyncio.wait_for(future, timeout)
        except TimeoutError:
            return False
        finally:
            self._pending.pop(run_id, None)

    async def request_credentials(self, run_id: str, info: dict, timeout: float) -> dict[str, str] | None:
        """Wait for credentials in memory only; values are never written to an event or checkpoint."""
        future: asyncio.Future[dict[str, str]] = asyncio.get_running_loop().create_future()
        self._credential_pending[run_id] = (info, future)
        try:
            return await asyncio.wait_for(future, timeout)
        except TimeoutError:
            return None
        finally:
            self._credential_pending.pop(run_id, None)

    def credentials_pending(self, run_id: str) -> dict | None:
        item = self._credential_pending.get(run_id)
        return item[0] if item else None

    def resolve_credentials(self, run_id: str, credentials: dict[str, str]) -> bool:
        """Deliver secret values directly to the waiting run task, never to persistent storage."""
        item = self._credential_pending.get(run_id)
        if item is None or item[1].done():
            return False
        item[1].set_result(dict(credentials))
        return True

    def pending(self, run_id: str) -> dict | None:
        item = self._pending.get(run_id)
        return item[0] if item else None

    def resolve(self, run_id: str, approved: bool) -> bool:
        """Answer the pending question. Returns False if nothing was waiting."""
        item = self._pending.get(run_id)
        if item is None or item[1].done():
            return False
        item[1].set_result(approved)
        return True
