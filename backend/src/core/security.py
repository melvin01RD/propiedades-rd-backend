import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import bcrypt
import jwt

from src.core.config import get_settings

settings = get_settings()

# bcrypt solo usa los primeros 72 bytes
BCRYPT_MAX_BYTES = 72


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode()[:BCRYPT_MAX_BYTES], bcrypt.gensalt()).decode()


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode()[:BCRYPT_MAX_BYTES], hashed_password.encode())
    except ValueError:  # hash dañado en la DB
        return False


def create_access_token(
    subject: str | Any,
    expires_delta: timedelta | None = None,
    role: str | None = None,
    version: int = 0,
) -> str:
    """
    `role` viaja en el token solo para que el frontend decida qué rutas mostrar.
    Los permisos reales se validan siempre contra el usuario en la DB.
    """
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    )
    payload = {"sub": str(subject), "exp": expire, "type": "access", "ver": version}
    if role is not None:
        payload["role"] = role
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def create_refresh_token(
    subject: str | Any, expires_delta: timedelta | None = None, version: int = 0
) -> str:
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(days=settings.refresh_token_expire_days)
    )
    # jti: sin él, dos tokens emitidos en el mismo segundo son idénticos y la
    # rotación invalidaría el token nuevo junto con el usado.
    payload = {
        "sub": str(subject), "exp": expire, "type": "refresh", "ver": version, "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


EmailTokenKind = Literal["verify", "reset", "unsubscribe"]
_EMAIL_TOKEN_LIFE = {
    "verify": timedelta(days=3),
    "reset": timedelta(minutes=30),
    "unsubscribe": timedelta(days=365),
}


def create_email_token(user_id: uuid.UUID, kind: EmailTokenKind, **claims: Any) -> str:
    """Para los enlaces de los correos. Cada tipo sirve solo para lo suyo."""
    payload = {
        **claims, "sub": str(user_id), "type": f"email-{kind}",
        "exp": datetime.now(timezone.utc) + _EMAIL_TOKEN_LIFE[kind],
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def read_email_token(token: str, kind: EmailTokenKind) -> dict | None:
    """None si es inválido, venció o es de otro tipo."""
    try:
        payload = decode_token(token)
    except jwt.PyJWTError:
        return None
    return payload if payload["type"] == f"email-{kind}" else None


def decode_token(token: str) -> dict:
    """Lanza jwt.PyJWTError si el token es inválido o venció."""
    return jwt.decode(
        token, settings.secret_key, algorithms=[settings.algorithm],
        options={"require": ["sub", "exp", "type"]},
    )
