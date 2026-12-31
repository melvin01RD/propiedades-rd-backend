import hashlib
import uuid

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.schemas.report_schemas import ReportCreate
from src.core.store import StoreUnavailable, get_store
from src.persistence.models.report import PropertyReport
from src.persistence.models.user import User
from src.services.property_service import property_service

MAX_REPORTS = 5
WINDOW_SECONDS = 3600
ONE_DAY = 86_400


class ReportService:

    async def create(
        self, db: AsyncSession, property_id: uuid.UUID, data: ReportCreate, reporter: User | None, ip: str
    ) -> None:
        # Con las reglas del detalle: no se puede reportar, ni descubrir, un anuncio oculto
        await property_service.get_detail(db, property_id, None)

        # Hash: la IP no debe quedar legible en Redis
        who = str(reporter.id) if reporter else hashlib.sha256(ip.encode()).hexdigest()
        try:
            total, _ = await get_store().increment(f"report:{who}", WINDOW_SECONDS)
            if total > MAX_REPORTS:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Ya enviaste varios reportes. Intenta más tarde.",
                )
            # Repetir el mismo reporte no crea otro; se responde igual
            if not await get_store().add_once(f"reported:{who}:{property_id}:{data.reason.value}", ONE_DAY):
                return
        except StoreUnavailable:
            pass

        db.add(PropertyReport(
            property_id=property_id,
            reporter_id=reporter.id if reporter else None,
            reason=data.reason,
            details=data.details,
        ))
        await db.flush()


report_service = ReportService()
