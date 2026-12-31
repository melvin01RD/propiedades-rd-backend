"""
Búsqueda por texto: "apartamentos en naco con piscina".

Cada palabra debe aparecer en la propiedad (AND entre palabras), sin distinguir
acentos ni mayúsculas. Las palabras que nombran un tipo o una operación se
comparan también con esos campos, para que "casas" encuentre lo publicado como
casa aunque el título no lo diga.
"""

import re
import unicodedata

from sqlalchemy import and_, func, or_

from src.persistence.models import (
    Amenity, OperationType, Property, PropertyType, Province, Sector,
)

MAX_TERMS = 10

_STOPWORDS = {"a", "al", "con", "de", "del", "el", "en", "la", "las", "los", "para", "por", "un", "una", "y"}

_TYPE_WORDS = {
    "apartamento": PropertyType.apartment,
    "apto": PropertyType.apartment,
    "casa": PropertyType.house,
    "villa": PropertyType.villa,
    "comercial": PropertyType.commercial,
    "comerciale": PropertyType.commercial,
    "local": PropertyType.commercial,
    "locale": PropertyType.commercial,
    "penthouse": PropertyType.penthouse,
    "townhouse": PropertyType.townhouse,
    "terreno": PropertyType.land,
    "solar": PropertyType.land,
    "solare": PropertyType.land,
    "finca": PropertyType.farm,
    "oficina": PropertyType.office,
    "nave": PropertyType.warehouse,
    "almacen": PropertyType.warehouse,
    "almacene": PropertyType.warehouse,
    "edificio": PropertyType.building,
    # "habitación" no: casi siempre es "apartamento de 2 habitaciones"
}

_OPERATION_WORDS = {
    "venta": OperationType.sale,
    "vender": OperationType.sale,
    "comprar": OperationType.sale,
    "alquiler": OperationType.rent,
    "alquilere": OperationType.rent,
    "alquilar": OperationType.rent,
    "renta": OperationType.rent,
}


def search_terms(query: str) -> list[str]:
    """Palabras útiles, sin acentos y en singular aproximado (sin la s final)."""
    plain = "".join(
        c for c in unicodedata.normalize("NFKD", query.lower()) if not unicodedata.combining(c)
    )
    words = re.findall(r"[^\W_]+", plain)
    useful = [w for w in words if w not in _STOPWORDS] or words
    singular = [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in useful]
    return list(dict.fromkeys(singular))[:MAX_TERMS]


def _plain(column):
    # translate() evita depender de la extensión unaccent
    return func.translate(func.lower(column), "ÁÉÍÓÚÜÑáéíóúüñ", "aeiouunaeiouun")


def _term_condition(term: str):
    if term in _OPERATION_WORDS:
        return Property.operation_type == _OPERATION_WORDS[term]

    # term solo tiene letras y números: no hay comodines de LIKE que escapar
    pattern = f"%{term}%"
    place = [
        _plain(Property.title).like(pattern),
        _plain(Property.city).like(pattern),
        _plain(Property.address).like(pattern),
        Property.province.has(_plain(Province.name).like(pattern)),
        Property.sector.has(_plain(Sector.name).like(pattern)),
    ]
    if term in _TYPE_WORDS:
        return or_(Property.property_type == _TYPE_WORDS[term], *place)
    return or_(
        *place,
        _plain(Property.description).like(pattern),
        Property.amenities.any(_plain(Amenity.name).like(pattern)),
    )


def text_condition(query: str):
    """Condición WHERE para el texto, o None si no contiene ninguna palabra."""
    terms = search_terms(query)
    return and_(*(_term_condition(t) for t in terms)) if terms else None
