"""
Contenido de los correos, en HTML y en texto.

El HTML usa tablas y estilos en línea porque Gmail y Outlook ignoran casi todo lo
demás. Todo dato de usuarios pasa por escape().
"""

from dataclasses import dataclass
from html import escape, unescape
from urllib.parse import quote, urlencode

from src.core.config import get_settings
from src.core.email import Email
from src.persistence.models.property import Currency, OperationType, Property

_PRIMARY = "#4338CA"
_TEXT = "#1E1B4B"
_MUTED = "#6B7280"


def frontend_link(path: str, **params: str) -> str:
    query = f"?{urlencode(params)}" if params else ""
    return f"{get_settings().frontend_url.rstrip('/')}{path}{query}"


def _layout(title: str, body: str, footer: str) -> str:
    return f"""<!doctype html>
<html lang="es">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{escape(title)}</title></head>
<body style="margin:0;background:#F8F7FF;font-family:Arial,Helvetica,sans-serif;color:{_TEXT}">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:32px 16px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;background:#FFFFFF;border-radius:16px">
<tr><td style="padding:28px 28px 0;font-size:20px;font-weight:bold;color:{_PRIMARY}">PropiedadesRD</td></tr>
<tr><td style="padding:20px 28px 28px;font-size:16px;line-height:1.55">
<h1 style="margin:0 0 12px;font-size:22px;line-height:1.3">{escape(title)}</h1>
{body}
</td></tr></table>
<p style="max-width:560px;margin:20px auto 0;font-size:13px;line-height:1.5;color:{_MUTED}">{footer}</p>
</td></tr></table>
</body>
</html>"""


def _button(url: str, label: str) -> str:
    return (
        f'<p style="margin:24px 0"><a href="{escape(url)}" style="display:inline-block;padding:13px 24px;'
        f'background:{_PRIMARY};color:#FFFFFF;border-radius:10px;font-weight:bold;text-decoration:none">{label}</a></p>'
    )


def _action_email(to: str, subject: str, title: str, intro: str, url: str, label: str, note: str) -> Email:
    body = (
        f"<p style=\"margin:0\">{intro}</p>{_button(url, label)}"
        f'<p style="margin:0;font-size:13px;color:{_MUTED}">Si el botón no abre, copia este enlace:<br>'
        f'<a href="{escape(url)}" style="color:{_PRIMARY};word-break:break-all">{escape(url)}</a></p>'
    )
    return Email(
        to=to, subject=subject, html=_layout(title, body, note),
        text=f"{title}\n\n{unescape(intro)}\n\n{label}: {url}\n\n{note}",
    )


def verify_email(to: str, token: str) -> Email:
    return _action_email(
        to, "Confirma tu correo en PropiedadesRD", "Confirma tu correo",
        "Así podemos avisarte de propiedades nuevas y ayudarte a recuperar tu cuenta.",
        frontend_link("/verificar", token=token), "Confirmar mi correo",
        "El enlace vence en 3 días. Si no creaste una cuenta en PropiedadesRD, ignora este mensaje.",
    )


def reset_password(to: str, token: str) -> Email:
    return _action_email(
        to, "Cambia tu contraseña de PropiedadesRD", "Cambia tu contraseña",
        "Recibimos una solicitud para cambiar la contraseña de tu cuenta.",
        frontend_link("/restablecer", token=token), "Elegir otra contraseña",
        "El enlace vence en 30 minutos y sirve una sola vez. Si no fuiste tú, ignora este mensaje: "
        "tu contraseña sigue igual.",
    )


def password_changed(to: str) -> Email:
    return _action_email(
        to, "Tu contraseña de PropiedadesRD cambió", "Tu contraseña cambió",
        "Cerramos la sesión en todos tus dispositivos. Entra de nuevo con la contraseña nueva.",
        frontend_link("/login"), "Iniciar sesión",
        "Si no fuiste tú, recupera tu cuenta desde «¿Olvidaste tu contraseña?» cuanto antes.",
    )


def property_suspended(to: str, prop: Property, reason: str) -> Email:
    return _action_email(
        to, f"Suspendimos tu anuncio «{prop.title}»", "Suspendimos tu anuncio",
        f"«{escape(prop.title)}» ya no aparece en PropiedadesRD. Motivo: {escape(reason)}",
        frontend_link(f"/propiedad/{prop.id}/editar"), "Revisar mi anuncio",
        "Corrige lo que indica el motivo y espera a que lo revisemos de nuevo para volver a publicarlo.",
    )


# ── Alertas ────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class AlertMatches:
    name: str
    filters: dict
    total: int
    properties: list[Property]  # las primeras; total puede ser mayor


def _price(prop: Property) -> str:
    symbol = "RD$" if prop.currency == Currency.DOP else "US$"
    amount = f"{prop.price:,.2f}".removesuffix(".00")
    return f"{symbol}{amount}{'/mes' if prop.operation_type == OperationType.rent else ''}"


def _facts(prop: Property) -> str:
    place = prop.sector.name if prop.sector else prop.city
    facts = [f"{place}, {prop.province.name}"]
    if prop.bedrooms:
        facts.append(f"{prop.bedrooms} hab.")
    if prop.bathrooms:
        facts.append(f"{prop.bathrooms} {'baño' if prop.bathrooms == 1 else 'baños'}")
    if prop.area_m2:
        facts.append(f"{prop.area_m2:,.2f}".rstrip("0").rstrip(".") + " m²")
    return " · ".join(facts)


def _thumbnail(prop: Property) -> str:
    if not prop.images:
        return ""
    cover = next((i for i in prop.images if i.is_cover), prop.images[0])
    src = cover.cloudinary_url.replace("/image/upload/", "/image/upload/c_fill,f_jpg,h_144,q_auto,w_192/", 1)
    return f'<img src="{escape(src)}" width="96" height="72" alt="" style="display:block;border-radius:8px">'


def search_link(filters: dict) -> str:
    params = [
        (key, str(item).lower() if isinstance(item, bool) else str(item))
        for key, value in filters.items()
        for item in (value if isinstance(value, list) else [value])
    ]
    query = urlencode(params, quote_via=quote)
    return frontend_link("/propiedades") + (f"?{query}" if query else "")


def new_properties(to: str, alerts: list[AlertMatches], unsubscribe_token: str) -> Email:
    total = sum(a.total for a in alerts)
    news = "1 propiedad nueva" if total == 1 else f"{total} propiedades nuevas"
    subject = f"{news} en «{alerts[0].name}»" if len(alerts) == 1 else f"{news} en tus alertas"

    html, text = [], []
    for alert in alerts:
        html.append(f'<h2 style="margin:24px 0 8px;font-size:17px">{escape(alert.name)}</h2>')
        text.append(f"{alert.name}\n")
        for prop in alert.properties:
            url = frontend_link(f"/propiedad/{prop.id}")
            html.append(
                '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 14px"><tr>'
                f'<td width="108" valign="top">{_thumbnail(prop)}</td><td valign="top" style="font-size:14px;line-height:1.45">'
                f'<a href="{escape(url)}" style="color:{_PRIMARY};font-size:16px;font-weight:bold;text-decoration:none">{escape(_price(prop))}</a><br>'
                f'<a href="{escape(url)}" style="color:{_TEXT};text-decoration:none">{escape(prop.title)}</a><br>'
                f'<span style="color:{_MUTED}">{escape(_facts(prop))}</span></td></tr></table>'
            )
            text.append(f"{_price(prop)} - {prop.title}\n{_facts(prop)}\n{url}\n")
        link = search_link(alert.filters)
        more = alert.total - len(alert.properties)
        label = f"Ver {more} más" if more > 0 else "Ver la búsqueda"
        html.append(f'<p style="margin:0"><a href="{escape(link)}" style="color:{_PRIMARY};font-weight:bold">{label}</a></p>')
        text.append(f"{label}: {link}\n")

    manage = frontend_link("/alertas")
    leave = frontend_link("/baja-alertas", token=unsubscribe_token)
    footer = (
        f'Recibes este correo por tus alertas en PropiedadesRD. <a href="{escape(manage)}" style="color:{_MUTED}">Administrar alertas</a>'
        f' · <a href="{escape(leave)}" style="color:{_MUTED}">Dejar de recibirlas</a>'
    )
    title = f"Hay {news}"
    return Email(
        to=to, subject=subject, html=_layout(title, "".join(html), footer),
        text=f"{title}\n\n" + "\n".join(text) + f"\nAdministrar alertas: {manage}\nDejar de recibirlas: {leave}",
        headers={
            # Botón "Anular suscripción" de Gmail; lo piden para envíos periódicos
            "List-Unsubscribe": f"<{frontend_link('/api/baja-alertas', token=unsubscribe_token)}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    )
