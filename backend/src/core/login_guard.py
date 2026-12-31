"""
Bloqueo temporal por cuenta tras varias contraseñas incorrectas.

Complementa el límite por IP: quien reparte los intentos entre muchas IPs sigue
frenado, porque aquí se cuenta por correo. Si Redis se cae, se permite el login:
el límite es una defensa extra y no debe dejar a todos fuera.
"""

import hashlib

from src.core.store import StoreUnavailable, get_store

MAX_FAILURES = 10
WINDOW_SECONDS = 300


def _key(email: str) -> str:
    # Hash: los correos no deben quedar legibles en Redis
    return "login:" + hashlib.sha256(email.encode()).hexdigest()


async def retry_after(email: str) -> int:
    """Segundos que faltan para poder intentar de nuevo; 0 si no está bloqueado."""
    try:
        failures, remaining = await get_store().peek(_key(email))
    except StoreUnavailable:
        return 0
    return remaining if failures >= MAX_FAILURES else 0


async def record_failure(email: str) -> None:
    try:
        await get_store().increment(_key(email), WINDOW_SECONDS)
    except StoreUnavailable:
        pass


async def reset(email: str) -> None:
    try:
        await get_store().delete(_key(email))
    except StoreUnavailable:
        pass
