"""
Envío de correos con Resend.

Sin RESEND_API_KEY no se envía nada: en desarrollo el texto del correo, con sus
enlaces, sale en la terminal, y así se puede probar todo el flujo sin cuenta.

https://resend.com/docs/api-reference/emails/send-email
"""

import asyncio
import logging
from dataclasses import dataclass, field

import httpx

from src.core.config import get_settings

logger = logging.getLogger("propiedades_rd.email")

_URL = "https://api.resend.com/emails"
_QUOTA_ERRORS = {"daily_quota_exceeded", "monthly_quota_exceeded"}


class EmailError(Exception):
    """El correo no salió."""


class EmailQuotaExceeded(EmailError):
    """Se acabó el cupo de Resend: no tiene sentido seguir intentando hoy."""


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    html: str
    text: str
    headers: dict[str, str] = field(default_factory=dict)
    # Resend ignora un segundo envío con la misma clave durante 24 horas
    idempotency_key: str | None = None


async def deliver(email: Email) -> None:
    """Envía el correo o lanza EmailError."""
    settings = get_settings()
    if not settings.can_send_email:
        if settings.is_production:
            raise EmailError("falta RESEND_API_KEY")
        logger.info(
            f"Correo NO enviado (falta RESEND_API_KEY). Este es su contenido:\n"
            f"--- Para: {email.to}\n--- Asunto: {email.subject}\n\n{email.text}\n---"
        )
        return

    headers = {"Authorization": f"Bearer {settings.resend_api_key}"}
    if email.idempotency_key:
        headers["Idempotency-Key"] = email.idempotency_key
    payload = {
        "from": settings.email_from,
        "to": [email.to],
        "subject": email.subject,
        "html": email.html,
        "text": email.text,
        "headers": email.headers,
    }

    async with httpx.AsyncClient(timeout=15) as client:
        for last_try in (False, True):
            try:
                response = await client.post(_URL, json=payload, headers=headers)
            except httpx.HTTPError as exc:
                raise EmailError(f"sin conexión con Resend ({type(exc).__name__})") from exc
            if response.is_success:
                return
            name, message = _error(response)
            if name in _QUOTA_ERRORS:
                raise EmailQuotaExceeded(name)
            if response.status_code != 429 or last_try:
                raise EmailError(f"Resend respondió {response.status_code} {name}: {message}")
            await asyncio.sleep(1)  # demasiados por segundo


def _error(response: httpx.Response) -> tuple[str, str]:
    try:
        body = response.json()
        return str(body.get("name", "")), str(body.get("message", ""))
    except (ValueError, AttributeError):
        return "", ""


async def send_in_background(email: Email) -> None:
    """Para BackgroundTasks: la respuesta ya se envió, así que un fallo solo se registra."""
    try:
        await deliver(email)
    except EmailError as exc:
        logger.error(f"No se pudo enviar «{email.subject}»: {exc}")
