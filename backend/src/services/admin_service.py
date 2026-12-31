"""Moderación: reportes, suspensiones, destacadas y sello de documentos."""

import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.schemas.admin_schemas import (
    AdminProperty, AdminPropertyPage, AdminPropertyUpdate, AdminReport, AdminReportPage, AdminReportUpdate,
)
from src.core.email import Email
from src.persistence.models import Property, PropertyStatus, ReportStatus
from src.persistence.repositories.admin_repository import admin_repository
from src.services import email_templates


def _not_found(what: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{what} no encontrado")


def _to_schema(prop: Property, open_reports: int) -> AdminProperty:
    publisher = prop.agent or prop.owner
    return AdminProperty(
        id=prop.id,
        title=prop.title,
        status=prop.status,
        price=prop.price,
        currency=prop.currency,
        operation_type=prop.operation_type,
        is_featured=prop.is_featured,
        documents_reviewed=prop.documents_reviewed,
        suspension_reason=prop.suspension_reason,
        publisher_name=f"{publisher.first_name} {publisher.last_name}".strip(),
        publisher_phone=publisher.phone,
        publisher_email=publisher.user.email,
        open_reports=open_reports,
        created_at=prop.created_at,
    )


class AdminService:

    async def get_properties(
        self, db: AsyncSession, q: str | None, status_filter: PropertyStatus | None, page: int
    ) -> AdminPropertyPage:
        result = await admin_repository.get_properties(db, q, status_filter, page)
        reports = await admin_repository.open_reports(db, [p.id for p in result.items])
        return AdminPropertyPage(
            items=[_to_schema(p, reports.get(p.id, 0)) for p in result.items],
            total=result.total, page=page, pages=result.pages,
        )

    async def update_property(
        self, db: AsyncSession, property_id: uuid.UUID, data: AdminPropertyUpdate
    ) -> tuple[AdminProperty, Email | None]:
        """Retorna el anuncio y, si se acaba de suspender, el correo para quien lo publicó."""
        prop = await admin_repository.get_property(db, property_id)
        if prop is None:
            raise _not_found("Anuncio")

        email = None
        if data.is_featured is not None:
            prop.is_featured = data.is_featured
        if data.documents_reviewed is not None and data.documents_reviewed != prop.documents_reviewed:
            prop.documents_reviewed_at = datetime.now(timezone.utc) if data.documents_reviewed else None
        if "suspension_reason" in data.model_fields_set:
            if data.suspension_reason:
                if data.suspension_reason != prop.suspension_reason:
                    email = email_templates.property_suspended(
                        (prop.agent or prop.owner).user.email, prop, data.suspension_reason
                    )
                prop.status = PropertyStatus.inactive
            # Al levantarla queda pausada: publicarla de nuevo lo decide su dueño
            prop.suspension_reason = data.suspension_reason
        await db.flush()

        reports = await admin_repository.open_reports(db, [prop.id])
        return _to_schema(prop, reports.get(prop.id, 0)), email

    async def get_reports(self, db: AsyncSession, status_filter: ReportStatus, page: int) -> AdminReportPage:
        result = await admin_repository.get_reports(db, status_filter, page)
        counts = await admin_repository.open_reports(db, [r.property_id for r in result.items])
        return AdminReportPage(
            items=[
                AdminReport(
                    id=r.id, reason=r.reason, details=r.details, status=r.status, created_at=r.created_at,
                    property=_to_schema(r.property, counts.get(r.property_id, 0)),
                )
                for r in result.items
            ],
            total=result.total, page=page, pages=result.pages,
        )

    async def review_report(self, db: AsyncSession, report_id: uuid.UUID, data: AdminReportUpdate) -> None:
        report = await admin_repository.get_report(db, report_id)
        if report is None:
            raise _not_found("Reporte")
        report.status = data.status
        report.reviewed_at = datetime.now(timezone.utc)
        await db.flush()


admin_service = AdminService()
