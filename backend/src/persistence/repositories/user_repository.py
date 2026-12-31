import uuid
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select, update
from sqlalchemy.orm import selectinload

from src.persistence.models.user import User
import src.persistence.models.owner  # noqa: F401 — registra backref User.owner
import src.persistence.models.agent  # noqa: F401 — registra backref User.agent


class UserRepository:

    async def get_by_email(self, db: AsyncSession, email: str) -> User | None:
        result = await db.execute(
            select(User)
            .options(selectinload(User.owner), selectinload(User.agent))
            .where(func.lower(User.email) == email.lower())
            # Mientras no se corra la migración puede haber cuentas repetidas
            .order_by(User.created_at)
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_by_id(self, db: AsyncSession, user_id: uuid.UUID) -> User | None:
        result = await db.execute(
            select(User)
            .options(selectinload(User.owner), selectinload(User.agent))
            .where(User.id == user_id)
        )
        return result.scalar_one_or_none()

    async def create(self, db: AsyncSession, email: str, password_hash: str, role: str) -> User:
        user = User(email=email, password_hash=password_hash, role=role)
        db.add(user)
        await db.flush()
        await db.refresh(user)
        return user

    async def change_password(
        self, db: AsyncSession, user_id: uuid.UUID, password_hash: str, version: int
    ) -> str | None:
        """
        Cambia la contraseña solo si nadie la cambió antes con esa misma versión, y
        cierra las sesiones. Retorna el correo, o None si el enlace ya se usó.
        """
        now = datetime.now(timezone.utc)
        return await db.scalar(
            update(User)
            .where(User.id == user_id, User.token_version == version, User.is_active)
            .values(
                password_hash=password_hash,
                token_version=User.token_version + 1,
                # Abrió un enlace que llegó a ese correo: queda confirmado
                email_verified_at=func.coalesce(User.email_verified_at, now),
                updated_at=now,
            )
            .returning(User.email)
        )


user_repository = UserRepository()
