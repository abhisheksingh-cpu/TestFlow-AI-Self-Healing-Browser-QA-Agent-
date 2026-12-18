"""Workspace-scoped append-only audit event writer with defensive metadata redaction."""
import uuid
from collections.abc import Mapping
from typing import Any

from app.db.tables import ActivityRow, current_actor_id, current_workspace_id

_SECRET_KEYS = ("password", "token", "secret", "api_key", "authorization", "cookie", "credential")


def _safe(value: Any, depth: int = 0) -> Any:
    if depth > 4:
        return "[truncated]"
    if isinstance(value, Mapping):
        result = {}
        for key, item in value.items():
            name = str(key)[:80]
            result[name] = "[redacted]" if any(part in name.lower() for part in _SECRET_KEYS) else _safe(item, depth + 1)
        return result
    if isinstance(value, (list, tuple)):
        return [_safe(item, depth + 1) for item in list(value)[:50]]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value[:1000] if isinstance(value, str) else value
    return str(value)[:500]


async def record_activity(sessions, action: str, *, workspace_id: str | None = None,
                          user_id: str | None = None, details: Mapping[str, Any] | None = None) -> None:
    """Append one workspace audit event; legacy API-key traffic has no workspace audit scope."""
    workspace = workspace_id if workspace_id is not None else current_workspace_id.get()
    if not workspace or workspace == "legacy":
        return
    async with sessions() as db:
        db.add(ActivityRow(
            id=uuid.uuid4().hex, workspace_id=workspace,
            user_id=user_id if user_id is not None else current_actor_id.get(),
            action=action[:80], details=_safe(dict(details or {})),
        ))
        await db.commit()
