"""
Contadores y marcas con vencimiento: límites de peticiones, intentos de login y
tokens usados.

Con Redis se comparten entre procesos y sobreviven a un reinicio. Sin Redis se
guardan en memoria, lo que basta para desarrollo. En producción Redis es
obligatorio: connect_store() falla al arrancar si no responde.
"""

import logging
import time
from typing import Protocol

from redis.asyncio import Redis
from redis.exceptions import RedisError

from src.core.config import Settings

logger = logging.getLogger("propiedades_rd.store")


class StoreUnavailable(Exception):
    """Redis dejó de responder. Cada caso decide si permitir o rechazar."""


class Store(Protocol):
    async def increment(self, key: str, ttl: int) -> tuple[int, int]:
        """Suma 1 y retorna (total, segundos para que el contador se reinicie)."""

    async def peek(self, key: str) -> tuple[int, int]:
        """Igual que increment, sin sumar. (0, 0) si no existe."""

    async def add_once(self, key: str, ttl: int) -> bool:
        """Crea la marca. False si ya existía; es atómico."""

    async def delete(self, key: str) -> None: ...

    async def close(self) -> None: ...


class MemoryStore:
    _CLEANUP_EVERY = 1_000

    def __init__(self) -> None:
        self._data: dict[str, tuple[int, float]] = {}
        self._writes = 0

    def _get(self, key: str) -> tuple[int, float] | None:
        entry = self._data.get(key)
        return entry if entry and entry[1] > time.monotonic() else None

    def _set(self, key: str, value: int, expires: float) -> None:
        self._writes += 1
        if self._writes % self._CLEANUP_EVERY == 0:
            now = time.monotonic()
            self._data = {k: v for k, v in self._data.items() if v[1] > now}
        self._data[key] = (value, expires)

    @staticmethod
    def _remaining(expires: float) -> int:
        return max(1, int(expires - time.monotonic()) + 1)

    async def increment(self, key: str, ttl: int) -> tuple[int, int]:
        value, expires = self._get(key) or (0, time.monotonic() + ttl)
        self._set(key, value + 1, expires)
        return value + 1, self._remaining(expires)

    async def peek(self, key: str) -> tuple[int, int]:
        entry = self._get(key)
        return (entry[0], self._remaining(entry[1])) if entry else (0, 0)

    async def add_once(self, key: str, ttl: int) -> bool:
        if self._get(key):
            return False
        self._set(key, 1, time.monotonic() + ttl)
        return True

    async def delete(self, key: str) -> None:
        self._data.pop(key, None)

    async def close(self) -> None:
        self._data.clear()


class RedisStore:
    PREFIX = "propiedades-rd:"

    # INCR y EXPIRE juntos: si fueran dos llamadas y la segunda fallara, el
    # contador nunca vencería y bloquearía para siempre.
    _INCREMENT = """
    local total = redis.call('INCR', KEYS[1])
    if total == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
    return {total, redis.call('TTL', KEYS[1])}
    """

    def __init__(self, client: Redis) -> None:
        self._client = client

    async def increment(self, key: str, ttl: int) -> tuple[int, int]:
        try:
            total, remaining = await self._client.eval(self._INCREMENT, 1, self.PREFIX + key, ttl)
        except (RedisError, OSError) as exc:
            raise StoreUnavailable from exc
        return int(total), max(1, int(remaining))

    async def peek(self, key: str) -> tuple[int, int]:
        try:
            value = await self._client.get(self.PREFIX + key)
            remaining = await self._client.ttl(self.PREFIX + key) if value else 0
        except (RedisError, OSError) as exc:
            raise StoreUnavailable from exc
        return (int(value), max(1, int(remaining))) if value else (0, 0)

    async def add_once(self, key: str, ttl: int) -> bool:
        try:
            return bool(await self._client.set(self.PREFIX + key, 1, ex=ttl, nx=True))
        except (RedisError, OSError) as exc:
            raise StoreUnavailable from exc

    async def delete(self, key: str) -> None:
        try:
            await self._client.delete(self.PREFIX + key)
        except (RedisError, OSError) as exc:
            raise StoreUnavailable from exc

    async def close(self) -> None:
        await self._client.aclose()


_store: Store = MemoryStore()


def get_store() -> Store:
    return _store


def set_store(store: Store) -> None:
    global _store
    _store = store


async def connect_store(settings: Settings) -> None:
    """Usa Redis si responde. Si no: en desarrollo, memoria; en producción, error."""
    client = None
    try:
        client = Redis.from_url(
            settings.redis_url, socket_connect_timeout=2, socket_timeout=2, health_check_interval=30
        )
        await client.ping()
    except (RedisError, OSError, ValueError) as exc:
        if client is not None:
            await client.aclose()
        if settings.is_production:
            raise RuntimeError("Redis no responde. Revisa REDIS_URL.") from exc
        logger.warning("Redis no está disponible; se usa la memoria del proceso (solo desarrollo)")
        set_store(MemoryStore())
        return

    logger.info("Conectado a Redis")
    set_store(RedisStore(client))
