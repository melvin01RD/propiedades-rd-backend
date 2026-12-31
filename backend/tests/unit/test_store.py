import asyncio
import os

import pytest
import pytest_asyncio
from redis.asyncio import Redis

from src.core.config import Settings
from src.core.store import MemoryStore, RedisStore, StoreUnavailable, connect_store, get_store

REDIS_TEST_URL = os.getenv("REDIS_TEST_URL")


@pytest_asyncio.fixture(params=["memory", "redis"])
async def store(request):
    if request.param == "memory":
        yield MemoryStore()
        return
    if not REDIS_TEST_URL:
        pytest.skip("Define REDIS_TEST_URL para probar contra Redis")
    client = Redis.from_url(REDIS_TEST_URL)
    await client.flushdb()
    redis_store = RedisStore(client)
    yield redis_store
    await redis_store.close()


@pytest.mark.asyncio
async def test_increment_and_peek(store):
    assert await store.peek("k") == (0, 0)
    assert (await store.increment("k", 60))[0] == 1
    total, remaining = await store.increment("k", 60)
    assert total == 2 and 0 < remaining <= 61
    assert (await store.peek("k"))[0] == 2
    await store.delete("k")
    assert await store.peek("k") == (0, 0)


@pytest.mark.asyncio
async def test_counter_expires(store):
    await store.increment("corto", 1)
    await asyncio.sleep(1.2)
    assert (await store.increment("corto", 60))[0] == 1


@pytest.mark.asyncio
async def test_add_once_only_one_wins(store):
    results = await asyncio.gather(*(store.add_once("token", 60) for _ in range(20)))
    assert results.count(True) == 1


@pytest.mark.asyncio
async def test_redis_down_raises_store_unavailable():
    down = RedisStore(Redis.from_url("redis://127.0.0.1:1", socket_connect_timeout=0.2))
    for call in (down.increment("k", 1), down.peek("k"), down.add_once("k", 1), down.delete("k")):
        with pytest.raises(StoreUnavailable):
            await call
    await down.close()


def settings(**values) -> Settings:
    return Settings(_env_file=None, **{
        "database_url": "postgresql+asyncpg://u:p@localhost/db", "secret_key": "k" * 32,
        "frontend_url": "https://x.example", "redis_url": "redis://127.0.0.1:1", "debug": False, "frontend_secret": "f", **values,
    })


@pytest.mark.asyncio
async def test_memory_only_allowed_outside_production():
    await connect_store(settings(environment="development"))
    assert isinstance(get_store(), MemoryStore)
    with pytest.raises(RuntimeError, match="Redis"):
        await connect_store(settings(environment="production"))
