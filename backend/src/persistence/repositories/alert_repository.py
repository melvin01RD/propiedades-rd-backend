import uuid
from itertools import groupby
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from src.persistence.models.alert import Alert
from src.persistence.models.user import User


class AlertRepository:

    async def get_by_id(self, db: AsyncSession, alert_id: uuid.UUID) -> Alert | None:
        return await db.get(Alert, alert_id)

    async def get_by_user(self, db: AsyncSession, user_id: uuid.UUID) -> list[Alert]:
        result = await db.execute(
            select(Alert)
            .where(Alert.user_id == user_id)
            .order_by(Alert.created_at.desc())
        )
        return list(result.scalars().all())

    async def count_by_user(self, db: AsyncSession, user_id: uuid.UUID) -> int:
        return await db.scalar(select(func.count()).select_from(Alert).where(Alert.user_id == user_id)) or 0

    async def active_by_user(self, db: AsyncSession) -> list[tuple[User, list[Alert]]]:
        """Alertas activas de quienes confirmaron su correo, agrupadas por persona."""
        result = await db.execute(
            select(User, Alert)
            .join(Alert, Alert.user_id == User.id)
            .where(Alert.is_active, User.is_active, User.email_verified_at.is_not(None))
            .order_by(User.id, Alert.created_at)
        )
        groups = groupby(result.all(), key=lambda row: row[0])
        return [(user, [alert for _, alert in rows]) for user, rows in groups]

    async def pause_all(self, db: AsyncSession, user_id: uuid.UUID) -> None:
        await db.execute(update(Alert).where(Alert.user_id == user_id).values(is_active=False))

    async def create(self, db: AsyncSession, user_id: uuid.UUID, data: dict) -> Alert:
        alert = Alert(user_id=user_id, **data)
        db.add(alert)
        await db.flush()
        await db.refresh(alert)
        return alert

    async def update(self, db: AsyncSession, alert: Alert, data: dict) -> Alert:
        for key, value in data.items():
            setattr(alert, key, value)
        await db.flush()
        await db.refresh(alert)
        return alert

    async def delete(self, db: AsyncSession, alert: Alert) -> None:
        await db.delete(alert)
        await db.flush()


alert_repository = AlertRepository()
