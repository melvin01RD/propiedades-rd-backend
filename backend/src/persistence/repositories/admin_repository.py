import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.persistence.models import Agent, Owner, Property, PropertyReport, PropertyStatus, ReportStatus
from src.persistence.repositories.property_repository import Page
from src.persistence.repositories.property_search import text_condition

PER_PAGE = 20

_PUBLISHER = (
    selectinload(Property.agent).selectinload(Agent.user),
    selectinload(Property.owner).selectinload(Owner.user),
)


class AdminRepository:

    async def get_properties(
        self, db: AsyncSession, q: str | None, status: PropertyStatus | None, page: int
    ) -> Page:
        conditions = []
        if status is not None:
            conditions.append(Property.status == status)
        if q and (condition := text_condition(q)) is not None:
            conditions.append(condition)
        stmt = (
            select(Property).where(*conditions).options(*_PUBLISHER)
            .order_by(Property.created_at.desc(), Property.id)
            .offset((page - 1) * PER_PAGE).limit(PER_PAGE)
        )
        total = await db.scalar(select(func.count()).select_from(Property).where(*conditions))
        return Page(items=list(await db.scalars(stmt)), total=total or 0, page=page, limit=PER_PAGE)

    async def get_property(self, db: AsyncSession, property_id: uuid.UUID) -> Property | None:
        return await db.scalar(select(Property).where(Property.id == property_id).options(*_PUBLISHER))

    async def get_reports(self, db: AsyncSession, status: ReportStatus, page: int) -> Page:
        condition = PropertyReport.status == status
        # Pendientes: primero el más viejo, para que ninguno se quede atrás
        order = PropertyReport.created_at.asc() if status == ReportStatus.open else PropertyReport.created_at.desc()
        load = selectinload(PropertyReport.property)
        stmt = (
            select(PropertyReport).where(condition)
            .options(
                load.selectinload(Property.agent).selectinload(Agent.user),
                load.selectinload(Property.owner).selectinload(Owner.user),
            )
            .order_by(order, PropertyReport.id)
            .offset((page - 1) * PER_PAGE).limit(PER_PAGE)
        )
        total = await db.scalar(select(func.count()).select_from(PropertyReport).where(condition))
        return Page(items=list(await db.scalars(stmt)), total=total or 0, page=page, limit=PER_PAGE)

    async def get_report(self, db: AsyncSession, report_id: uuid.UUID) -> PropertyReport | None:
        return await db.get(PropertyReport, report_id)

    async def open_reports(self, db: AsyncSession, property_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
        rows = await db.execute(
            select(PropertyReport.property_id, func.count())
            .where(PropertyReport.property_id.in_(property_ids), PropertyReport.status == ReportStatus.open)
            .group_by(PropertyReport.property_id)
        )
        return dict(rows.tuples().all())


admin_repository = AdminRepository()
