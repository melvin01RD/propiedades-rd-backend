import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.schemas.admin_schemas import (
    AdminProperty, AdminPropertyPage, AdminPropertyUpdate, AdminReportPage, AdminReportUpdate,
)
from src.core.dependencies import get_db, require_admin
from src.core.email import send_in_background
from src.persistence.models.property import PropertyStatus
from src.persistence.models.report import ReportStatus
from src.services.admin_service import admin_service

# La dependencia va en el router: una ruta nueva queda protegida sin acordarse
router = APIRouter(prefix="/admin", tags=["Administración"], dependencies=[Depends(require_admin)])

PageNumber = Query(1, ge=1, le=100_000)


@router.get("/properties", response_model=AdminPropertyPage, summary="Anuncios en cualquier estado")
async def list_properties(
    q: str | None = Query(None, max_length=100),
    status_filter: PropertyStatus | None = Query(None, alias="status"),
    page: int = PageNumber,
    db: AsyncSession = Depends(get_db),
):
    return await admin_service.get_properties(db, q, status_filter, page)


@router.put("/properties/{property_id}", response_model=AdminProperty, summary="Destacar, sellar o suspender")
async def update_property(
    property_id: uuid.UUID, data: AdminPropertyUpdate, tasks: BackgroundTasks, db: AsyncSession = Depends(get_db)
):
    prop, email = await admin_service.update_property(db, property_id, data)
    if email:
        tasks.add_task(send_in_background, email)
    return prop


@router.get("/reports", response_model=AdminReportPage, summary="Reportes de anuncios")
async def list_reports(
    status_filter: ReportStatus = Query(ReportStatus.open, alias="status"),
    page: int = PageNumber,
    db: AsyncSession = Depends(get_db),
):
    return await admin_service.get_reports(db, status_filter, page)


@router.put("/reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Cerrar un reporte")
async def review_report(report_id: uuid.UUID, data: AdminReportUpdate, db: AsyncSession = Depends(get_db)):
    await admin_service.review_report(db, report_id, data)
