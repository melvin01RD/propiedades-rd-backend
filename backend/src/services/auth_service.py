import hashlib
import logging
import time
import uuid

from fastapi import HTTPException, status
from jwt import PyJWTError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core import login_guard
from src.core.security import (
    hash_password,
    verify_password,
    create_access_token,
    create_refresh_token,
    decode_token,
)
from src.core.store import StoreUnavailable, get_store
from src.persistence.repositories.user_repository import user_repository
from src.api.schemas.auth import RegisterRequest, LoginRequest, TokenResponse, RefreshRequest

logger = logging.getLogger("propiedades_rd.auth")


async def _use_refresh_token(token: str, payload: dict) -> bool:
    """
    Marca el token como usado hasta que venza. False si ya lo estaba. Al ser
    atómico, dos peticiones simultáneas no pueden renovar con el mismo token.
    """
    token_id = payload.get("jti") or hashlib.sha256(token.encode()).hexdigest()
    ttl = max(1, int(payload["exp"] - time.time()) + 1)
    return await get_store().add_once(f"refresh-used:{token_id}", ttl)


def _refresh_payload(token: str) -> dict | None:
    try:
        payload = decode_token(token)
    except PyJWTError:
        return None
    return payload if payload["type"] == "refresh" else None


class AuthService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def register(self, data: RegisterRequest) -> tuple[TokenResponse, str]:
        """
        Retorna (TokenResponse, refresh_token), igual que login: el usuario
        queda con sesión completa al registrarse.
        """
        existing = await user_repository.get_by_email(self.db, data.email)
        already_registered = HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered",
        )
        if existing:
            raise already_registered

        try:
            user = await user_repository.create(
                self.db,
                email=data.email,
                password_hash=hash_password(data.password),
                role=data.role,
            )
        except IntegrityError:
            # Otra petición registró el mismo correo después de la consulta
            raise already_registered

        access_token = create_access_token(str(user.id), role=user.role.value)
        refresh_token = create_refresh_token(str(user.id))
        return TokenResponse(access_token=access_token), refresh_token

    async def login(self, data: LoginRequest) -> tuple[TokenResponse, str]:
        """
        Retorna (TokenResponse, refresh_token).
        El caller (controller) es responsable de setear la cookie HttpOnly.
        """
        retry_after = await login_guard.retry_after(data.email)
        if retry_after:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Demasiados intentos. Espera unos minutos.",
                headers={"Retry-After": str(retry_after)},
            )

        user = await user_repository.get_by_email(self.db, data.email)
        if not user or not verify_password(data.password, user.password_hash):
            await login_guard.record_failure(data.email)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials",
            )

        await login_guard.reset(data.email)

        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account disabled",
            )

        access_token = create_access_token(str(user.id), role=user.role.value)
        refresh_token = create_refresh_token(str(user.id))
        return TokenResponse(access_token=access_token), refresh_token

    async def refresh(self, data: RefreshRequest) -> tuple[TokenResponse, str]:
        credentials_exception = HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token inválido o expirado",
        )

        payload = _refresh_payload(data.refresh_token)
        if payload is None:
            raise credentials_exception

        user = await user_repository.get_by_id(self.db, uuid.UUID(payload["sub"]))
        if not user or not user.is_active:
            raise credentials_exception

        # Rotación: invalida el refresh token usado, emite uno nuevo
        try:
            if not await _use_refresh_token(data.refresh_token, payload):
                raise credentials_exception
        except StoreUnavailable:
            # Sin poder comprobar si ya se usó, no se renueva. 503 y no 401: la
            # sesión sigue siendo válida y el frontend la conserva.
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="No se pudo renovar la sesión. Intenta de nuevo.",
            )
        new_access_token = create_access_token(str(user.id), role=user.role.value)
        new_refresh_token = create_refresh_token(str(user.id))
        return TokenResponse(access_token=new_access_token), new_refresh_token

    async def logout(self, refresh_token: str) -> None:
        """
        Invalida el refresh token. El access token expira solo (15 min).
        """
        payload = _refresh_payload(refresh_token)
        if payload is None:
            return
        try:
            await _use_refresh_token(refresh_token, payload)
        except StoreUnavailable:
            logger.error("Redis no responde: no se pudo revocar un refresh token al cerrar sesión")
