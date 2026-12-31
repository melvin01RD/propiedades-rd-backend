"""
Tipos compartidos por los schemas de entrada.
Los límites son los de las columnas en la DB: así un dato imposible responde 422
con el campo señalado, y no un error 500 al guardar.
"""

import re
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, BeforeValidator, Field, StringConstraints

PG_INT_MAX = 2_147_483_647


def _reject_null_byte(value: str) -> str:
    # PostgreSQL no puede guardar \x00 en columnas de texto
    if "\x00" in value:
        raise ValueError("El texto contiene caracteres no permitidos")
    return value


def _blank_to_none(value):
    return None if isinstance(value, str) and not value.strip() else value


def _validate_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    if not re.fullmatch(r"\+?[\d\s().-]+", value) or not 10 <= len(digits) <= 15:
        raise ValueError("Escribe el número completo, ej. 809-555-1234")
    return value


Text = Annotated[str, StringConstraints(strip_whitespace=True), AfterValidator(_reject_null_byte)]
PersonName = Annotated[Text, Field(min_length=1, max_length=100)]

# Campos opcionales: "" equivale a borrar el dato
Phone = Annotated[
    Annotated[Text, Field(max_length=20), AfterValidator(_validate_phone)] | None,
    BeforeValidator(_blank_to_none),
]


def optional_text(max_length: int):
    return Annotated[
        Annotated[Text, Field(max_length=max_length)] | None,
        BeforeValidator(_blank_to_none),
    ]


CatalogId = Annotated[int, Field(ge=1, le=PG_INT_MAX)]
Price = Annotated[Decimal, Field(ge=Decimal("0.01"), le=Decimal("9999999999999.99"))]
Area = Annotated[Decimal, Field(ge=Decimal("0.01"), le=Decimal("99999999.99"))]

# Rectángulo que cubre el país: detecta coordenadas invertidas o de otro lugar
Latitude = Annotated[float, Field(ge=17.3, le=20.1, allow_inf_nan=False)]
Longitude = Annotated[float, Field(ge=-72.1, le=-68.2, allow_inf_nan=False)]


def parse_bbox(value: str) -> tuple[float, float, float, float]:
    """"oeste,sur,este,norte" → números. ValueError si no es un rectángulo válido."""
    message = "Usa oeste,sur,este,norte. Ej. -70.0,18.4,-69.8,18.5"
    try:
        west, south, east, north = (float(part) for part in value.split(","))
    except ValueError:
        raise ValueError(message) from None
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError(message)
    return west, south, east, north


def _validate_bbox(value: str) -> str:
    parse_bbox(value)
    return value


# Sigue siendo texto: FastAPI leería una tupla como parámetro repetido
BoundingBox = Annotated[str, Field(max_length=120), AfterValidator(_validate_bbox)]


def reject_explicit_null(value):
    """Para updates: omitir el campo es válido; mandarlo en null, no."""
    if value is None:
        raise ValueError("Este campo no puede quedar vacío")
    return value
