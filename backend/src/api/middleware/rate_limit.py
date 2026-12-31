import secrets
import logging
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from src.core.config import get_settings
from src.core.store import StoreUnavailable, get_store

logger = logging.getLogger("propiedades_rd.rate_limit")


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    Rate limiting por ventana fija; los contadores viven en src/core/store.py.
    Si Redis se cae se permite el paso: es preferible a rechazar a todos.
    Límites:
    - /auth/register: 5 requests / 60s por IP
    - /auth/login: 10 requests / 60s por IP
    - /auth/forgot-password: 5 requests / 60s por IP
    - /auth/reset-password: 10 requests / 60s por IP
    - Global: 100 requests / 60s por IP
    """

    LIMITS = {
        "/auth/register": (5, 60),
        "/auth/login": (10, 60),
        "/auth/forgot-password": (5, 60),
        "/auth/reset-password": (10, 60),
    }
    GLOBAL_LIMIT = (100, 60)

    def _get_client_ip(self, request: Request) -> str:
        """
        X-Forwarded-For lo puede escribir cualquiera, así que solo se acepta si la
        petición viene de nuestro frontend, que lo prueba con FRONTEND_SECRET.
        """
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded and self._is_frontend(request):
            return forwarded.split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    def _is_frontend(self, request: Request) -> bool:
        expected = get_settings().frontend_secret
        received = request.headers.get("X-Frontend-Secret", "")
        return bool(expected) and secrets.compare_digest(received.encode(), expected.encode())

    async def _retry_after(self, key: str, limit: int, window: int) -> int:
        """Segundos de espera; 0 si todavía está dentro del límite."""
        try:
            total, remaining = await get_store().increment(f"rate:{key}", window)
        except StoreUnavailable:
            logger.error("Redis no responde: límite de peticiones desactivado")
            return 0
        return remaining if total > limit else 0

    def _rejection(self, path: str, retry_after: int) -> JSONResponse:
        return JSONResponse(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            content={
                "error": {
                    "code": 429,
                    "message": f"Too many requests. Retry after {retry_after}s",
                    "path": path,
                }
            },
        )

    async def dispatch(self, request: Request, call_next) -> Response:
        # Saltar health check y docs
        if request.url.path in ("/health", "/docs", "/openapi.json", "/redoc"):
            return await call_next(request)

        ip = self._get_client_ip(request)
        path = request.url.path

        # Rate limit específico por endpoint
        if path in self.LIMITS:
            retry_after = await self._retry_after(f"{ip}:{path}", *self.LIMITS[path])
            if retry_after:
                logger.warning(f"Rate limit hit: {ip} on {path}")
                return self._rejection(path, retry_after)

        # Rate limit global
        retry_after = await self._retry_after(f"{ip}:global", *self.GLOBAL_LIMIT)
        if retry_after:
            logger.warning(f"Global rate limit hit: {ip}")
            return self._rejection(path, retry_after)

        return await call_next(request)
