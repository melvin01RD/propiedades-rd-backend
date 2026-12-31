"""
Convierte una cuenta en administrador.

    python -m src.jobs.make_admin correo@ejemplo.com

La API no permite registrarse como administrador: solo se hace desde aquí, con
acceso a la base de datos.
"""

import asyncio
import sys

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import AsyncSessionFactory, engine
from src.persistence.models import Property
from src.persistence.models.agent import Agent
from src.persistence.models.owner import Owner
from src.persistence.models.user import UserRole
from src.persistence.repositories.user_repository import user_repository


async def make_admin(db: AsyncSession, email: str) -> str:
    """Retorna el mensaje a mostrar; ValueError si no se puede."""
    user = await user_repository.get_by_email(db, email.strip())
    if user is None:
        raise ValueError(f"No hay ninguna cuenta con {email}. Regístrala primero en el sitio.")
    if user.role == UserRole.admin:
        return f"{user.email} ya es administrador."
    properties = await db.scalar(
        select(func.count()).select_from(Property).where(or_(
            Property.agent.has(Agent.user_id == user.id), Property.owner.has(Owner.user_id == user.id),
        ))
    )
    if properties:
        raise ValueError(
            f"{user.email} ya tiene {properties} propiedad(es), y un administrador no publica. Usa otra cuenta."
        )
    user.role = UserRole.admin
    user.token_version += 1  # el rol viaja en el token: debe volver a entrar
    await db.commit()
    return f"Listo: {user.email} es administrador. Cierra la sesión y entra de nuevo."


async def main() -> int:
    if len(sys.argv) != 2:
        print("Uso: python -m src.jobs.make_admin correo@ejemplo.com")
        return 2
    try:
        async with AsyncSessionFactory() as db:
            print(await make_admin(db, sys.argv[1]))
        return 0
    except ValueError as error:
        print(error)
        return 1
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
