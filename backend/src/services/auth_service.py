import hashlib
import logging
import time
import uuid
from datetime import datetime, timezone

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
    create_email_token,
    read_email_token,
    decode_token,
)
from src.core.store import StoreUnavailable, get_store
from src.core.email import Email
from src.persistence.models.user import User
from src.persistence.repositories.user_repository import user_repository
from src.services import email_templates
from src.api.schemas.auth import (
    RegisterRequest, LoginRequest, TokenResponse, RefreshRequest, ResetPasswordRequest,
)

logger = logging.getLogger("propiedades_rd.auth")

# Por persona y tipo de correo
MAX_EMAILS = 3
EMAIL_WINDOW_SECONDS = 3600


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


def _new_session(user: User) -> tuple[TokenResponse, str]:
    access_token = create_access_token(str(user.id), role=user.role.value, version=user.token_version)
    return TokenResponse(access_token=access_token), create_refresh_token(str(user.id), version=user.token_version)


async def _may_send(kind: str, user_id: uuid.UUID) -> bool:
    """Evita llenarle el buzón a alguien, y gastar el cupo, repitiendo la solicitud."""
    try:
        total, _ = await get_store().increment(f"email:{kind}:{user_id}", EMAIL_WINDOW_SECONDS)
    except StoreUnavailable:
        return True
    return total <= MAX_EMAILS


def _invalid_link() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST, detail="El enlace no es válido, ya se usó o venció"
    )


class AuthService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def register(self, data: RegisterRequest) -> User:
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

        return user

    def start_session(self, user: User) -> tuple[TokenResponse, str]:
        """(TokenResponse, refresh_token)"""
        return _new_session(user)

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

        return _new_session(user)

    async def refresh(self, data: RefreshRequest) -> tuple[TokenResponse, str]:
        credentials_exception = HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token inválido o expirado",
        )

        payload = _refresh_payload(data.refresh_token)
        if payload is None:
            raise credentials_exception

        user = await user_repository.get_by_id(self.db, uuid.UUID(payload["sub"]))
        if not user or not user.is_active or payload.get("ver", 0) != user.token_version:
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
        return _new_session(user)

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

    # ── Correos de la cuenta ───────────────────────────────────────────
    # Retornan el correo a enviar; quien llama lo manda después de responder.

    def verification_email(self, user: User) -> Email:
        # El correo va en el token: si algún día se puede cambiar, el enlace viejo no confirma el nuevo
        return email_templates.verify_email(
            user.email, create_email_token(user.id, "verify", email=user.email)
        )

    async def resend_verification(self, user: User) -> Email | None:
        if user.email_verified_at:
            return None
        if not await _may_send("verify", user.id):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Ya te enviamos varios correos. Espera una hora.",
            )
        return self.verification_email(user)

    async def verify_email(self, token: str) -> None:
        payload = read_email_token(token, "verify")
        user = await user_repository.get_by_id(self.db, uuid.UUID(payload["sub"])) if payload else None
        if user is None or user.email != payload.get("email"):
            raise _invalid_link()
        if user.email_verified_at is None:
            user.email_verified_at = datetime.now(timezone.utc)
            await self.db.flush()

    async def forgot_password(self, address: str) -> Email | None:
        """None si no hay cuenta; la API responde igual para no revelar quién está registrado."""
        user = await user_repository.get_by_email(self.db, address)
        if user is None or not user.is_active or not await _may_send("reset", user.id):
            return None
        # ver hace que el enlace sirva una sola vez: cambia junto con la contraseña
        token = create_email_token(user.id, "reset", ver=user.token_version)
        return email_templates.reset_password(user.email, token)

    async def reset_password(self, data: ResetPasswordRequest) -> Email:
        payload = read_email_token(data.token, "reset")
        if payload is None:
            raise _invalid_link()
        address = await user_repository.change_password(
            self.db, uuid.UUID(payload["sub"]), hash_password(data.password), payload["ver"]
        )
        if address is None:
            raise _invalid_link()
        await login_guard.reset(address)
        return email_templates.password_changed(address)
