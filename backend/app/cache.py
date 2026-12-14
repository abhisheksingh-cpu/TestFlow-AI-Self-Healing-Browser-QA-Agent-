"""Small cache interface with in-memory and Redis implementations.

Used for two things: caching LLM replies and counting requests for rate limiting.
"""

import time
from typing import Protocol


class Cache(Protocol):
    async def get(self, key: str) -> str | None: ...
    async def set(self, key: str, value: str, ttl_seconds: int) -> None: ...
    async def incr(self, key: str, ttl_seconds: int) -> int: ...
    async def aclose(self) -> None: ...


class MemoryCache:
    """Per-process cache. Good for development and tests; not shared between workers."""

    def __init__(self) -> None:
        self._data: dict[str, tuple[str, float]] = {}  # key -> (value, expires_at)

    def _live(self, key: str) -> str | None:
        item = self._data.get(key)
        if item is None:
            return None
        value, expires_at = item
        if time.monotonic() >= expires_at:
            del self._data[key]
            return None
        return value

    async def get(self, key: str) -> str | None:
        return self._live(key)

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self._data[key] = (value, time.monotonic() + ttl_seconds)

    async def incr(self, key: str, ttl_seconds: int) -> int:
        current = self._live(key)
        if current is None:  # first hit starts a new window
            self._data[key] = ("1", time.monotonic() + ttl_seconds)
            return 1
        count = int(current) + 1
        self._data[key] = (str(count), self._data[key][1])  # keep the window's expiry
        return count

    async def aclose(self) -> None:
        self._data.clear()


class RedisCache:
    """Shared cache for multi-worker deployments (Upstash, Redis Cloud, local Redis)."""

    def __init__(self, url: str) -> None:
        import redis.asyncio as redis  # imported here so the package is optional in dev

        self._redis = redis.from_url(url, decode_responses=True)

    async def get(self, key: str) -> str | None:
        return await self._redis.get(key)

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        await self._redis.set(key, value, ex=ttl_seconds)

    async def incr(self, key: str, ttl_seconds: int) -> int:
        count = await self._redis.incr(key)
        if count == 1:  # first hit: start the window
            await self._redis.expire(key, ttl_seconds)
        return int(count)

    async def aclose(self) -> None:
        await self._redis.aclose()


def build_cache(redis_url: str) -> Cache:
    return RedisCache(redis_url) if redis_url else MemoryCache()
