import secrets

from fastapi import Request

from src.core.config import get_settings


def client_ip(request: Request) -> str:
    """
    X-Forwarded-For lo puede escribir cualquiera, así que solo se acepta si la
    petición viene de nuestro frontend, que lo prueba con FRONTEND_SECRET.
    """
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded and _is_frontend(request):
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _is_frontend(request: Request) -> bool:
    expected = get_settings().frontend_secret
    received = request.headers.get("X-Frontend-Secret", "")
    return bool(expected) and secrets.compare_digest(received.encode(), expected.encode())
