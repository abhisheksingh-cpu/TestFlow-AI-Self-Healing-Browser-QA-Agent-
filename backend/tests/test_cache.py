from app.cache import MemoryCache


async def test_set_get_and_expiry():
    cache = MemoryCache()
    await cache.set("a", "1", ttl_seconds=60)
    assert await cache.get("a") == "1"
    await cache.set("b", "2", ttl_seconds=0)  # already expired
    assert await cache.get("b") is None


async def test_incr_counts_within_window():
    cache = MemoryCache()
    assert [await cache.incr("k", 60) for _ in range(3)] == [1, 2, 3]
