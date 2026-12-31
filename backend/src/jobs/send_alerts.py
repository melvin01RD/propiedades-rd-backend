"""
Correo diario con las propiedades nuevas de cada alerta.

    python -m src.jobs.send_alerts

Un solo correo por persona, aunque tenga varias alertas. Si falla a mitad se puede
volver a correr: cada persona se guarda por separado y solo se marca lo enviado.
"""

import asyncio
import logging
import sys
from datetime import datetime, timezone

from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.schemas.property_schemas import PropertyFilters
from src.core.database import AsyncSessionFactory, engine
from src.core.email import EmailError, EmailQuotaExceeded, deliver
from src.core.security import create_email_token
from src.persistence.models.alert import Alert
from src.persistence.models.user import User
from src.persistence.repositories.alert_repository import alert_repository
from src.persistence.repositories.property_repository import property_repository
from src.services import email_templates
from src.services.property_service import property_service

logger = logging.getLogger("propiedades_rd.alerts")

PROPERTIES_PER_ALERT = 5
# Resend acepta 10 por segundo entre todos los proyectos de la cuenta
PAUSE_SECONDS = 0.2
_LOCK_ID = 20261231


async def _matches(
    db: AsyncSession, alert: Alert, user: User, until: datetime
) -> email_templates.AlertMatches | None:
    try:
        filters = PropertyFilters(**alert.filters, limit=PROPERTIES_PER_ALERT)
    except ValidationError:
        logger.error(f"La alerta {alert.id} tiene filtros que ya no son válidos")
        return None

    search = property_service.to_repo_filter(filters)
    search.published_after = alert.last_triggered_at or alert.created_at
    search.published_until = until
    search.not_published_by = user.id
    page = await property_repository.get_all(db, search)
    if not page.total:
        return None
    return email_templates.AlertMatches(
        name=alert.name or "Tu búsqueda", filters=alert.filters, total=page.total, properties=page.items,
    )


async def send_alerts(db: AsyncSession, now: datetime | None = None) -> tuple[int, int]:
    """Retorna (correos enviados, fallidos)."""
    now = now or datetime.now(timezone.utc)
    sent = failed = 0
    for user, alerts in await alert_repository.active_by_user(db):
        found = [(alert, match) for alert in alerts if (match := await _matches(db, alert, user, now))]
        if not found:
            continue
        token = create_email_token(user.id, "unsubscribe")
        email = email_templates.new_properties(user.email, [match for _, match in found], token)
        try:
            await deliver(email)
        except EmailQuotaExceeded as exc:
            logger.error(f"Cupo de Resend agotado ({exc}). El resto saldrá en la próxima corrida.")
            failed += 1
            break
        except EmailError as exc:
            logger.error(f"No se pudo avisar al usuario {user.id}: {exc}")
            failed += 1
            continue
        for alert, _ in found:
            alert.last_triggered_at = now
        await db.commit()
        sent += 1
        await asyncio.sleep(PAUSE_SECONDS)
    return sent, failed


async def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
    try:
        # El candado vive en su propia conexión: sigue puesto tras cada commit
        async with engine.connect() as lock, AsyncSessionFactory() as db:
            if not await lock.scalar(text("SELECT pg_try_advisory_xact_lock(:id)"), {"id": _LOCK_ID}):
                logger.warning("Ya hay otro envío de alertas en curso")
                return 0
            sent, failed = await send_alerts(db)
            logger.info(f"Alertas: {sent} correo(s) enviado(s), {failed} fallido(s)")
            return 1 if failed else 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
