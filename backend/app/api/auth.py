
import secrets

from fastapi import HTTPException, Request


async def require_api_key(request: Request) -> None:
    settings = request.app.state.settings

    # The public demo is intentionally accessible without credentials.
    if settings.demo_mode:
        return

    # Dashboard configuration must remain publicly readable.
    if request.url.path == "/api/config":
        return

    if not settings.api_key:
        raise HTTPException(
            status_code=503,
            detail="Live API authentication is not configured",
        )

    supplied_key = request.headers.get("X-API-Key", "")
    if not secrets.compare_digest(supplied_key, settings.api_key):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API key",
        )
