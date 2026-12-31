"""
Schemas de propiedades:
- PropertyCreate   → POST /properties
- PropertyUpdate   → PUT /properties/{id}
- PropertyResponse → respuesta completa
- PropertyListItem → respuesta en listado (más ligera)
- PropertyFilters  → query params para GET /properties y /properties/map
- PropertyMapResponse → puntos del mapa
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator

from src.persistence.models.property import (
    PropertyType, OperationType, Currency, PropertyStatus
)
from src.api.schemas.common import (
    Area, BoundingBox, CatalogId, Latitude, Longitude, Price, Text,
    optional_text, reject_explicit_null,
)
from src.api.schemas.catalog_schemas import (
    ProvinceResponse, SectorResponse, AmenityResponse
)


# ── Imagen embebida en la respuesta ───────────────────────────────────────────

class PropertyImageEmbed(BaseModel):
    id:                 uuid.UUID
    cloudinary_url:     str
    is_cover:           bool
    sort_order:         int

    model_config = {"from_attributes": True}


# ── Punto en el mapa ──────────────────────────────────────────────────────────

class LocationInput(BaseModel):
    """Punto opcional en el mapa. En null los dos: se quita."""
    latitude:  Latitude | None  = None
    longitude: Longitude | None = None

    @model_validator(mode="after")
    def point_must_be_complete(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Envía latitude y longitude juntas")
        # Si solo viene una en null, la otra se borra también
        if {"latitude", "longitude"} & self.model_fields_set:
            self.model_fields_set.update({"latitude", "longitude"})
        return self


# ── Mantenimiento y mobiliario ────────────────────────────────────────────────

class DetailsInput(BaseModel):
    furnished:            bool | None     = None
    maintenance_included: bool            = False
    maintenance_fee:      Price | None    = None
    maintenance_currency: Currency        = Currency.DOP

    @model_validator(mode="after")
    def maintenance_is_included_or_has_a_fee(self):
        if self.maintenance_included and self.maintenance_fee is not None:
            raise ValueError("El mantenimiento está incluido o tiene un monto, no las dos cosas")
        return self


# ── Create ─────────────────────────────────────────────────────────────────────

class PropertyCreate(LocationInput, DetailsInput):
    title:          Text             = Field(..., min_length=5, max_length=200)
    description:    optional_text(10_000) = None
    property_type:  PropertyType
    operation_type: OperationType
    price:          Price
    currency:       Currency        = Currency.USD

    bedrooms:       int | None      = Field(None, ge=0, le=50)
    bathrooms:      int | None      = Field(None, ge=0, le=50)
    parking_spots:  int | None      = Field(None, ge=0, le=50)
    area_m2:        Area | None     = None
    floors:         int | None      = Field(None, ge=1, le=200)
    year_built:     int | None      = Field(None, ge=1800, le=2100)

    province_id:    CatalogId
    sector_id:      CatalogId | None = None
    city:           Text             = Field(..., min_length=2, max_length=100)
    address:        optional_text(255) = None

    # Se crea como borrador salvo que se pida publicarla de una vez
    status:         PropertyStatus  = PropertyStatus.draft

    # IDs de amenidades a asociar
    amenity_ids:    list[CatalogId] = Field(default_factory=list, max_length=100)

    @field_validator("status")
    @classmethod
    def status_must_be_initial(cls, v: PropertyStatus) -> PropertyStatus:
        if v not in (PropertyStatus.draft, PropertyStatus.active):
            raise ValueError("Una propiedad nueva solo puede ser borrador o activa")
        return v


# ── Update (todos los campos opcionales) ──────────────────────────────────────

class PropertyUpdate(LocationInput, DetailsInput):
    title:          Text | None      = Field(None, min_length=5, max_length=200)
    description:    optional_text(10_000) = None
    property_type:  PropertyType | None  = None
    operation_type: OperationType | None = None
    price:          Price | None    = None
    currency:       Currency | None = None

    bedrooms:       int | None      = Field(None, ge=0, le=50)
    bathrooms:      int | None      = Field(None, ge=0, le=50)
    parking_spots:  int | None      = Field(None, ge=0, le=50)
    area_m2:        Area | None     = None
    floors:         int | None      = Field(None, ge=1, le=200)
    year_built:     int | None      = Field(None, ge=1800, le=2100)

    province_id:    CatalogId | None = None
    sector_id:      CatalogId | None = None
    city:           Text | None      = Field(None, min_length=2, max_length=100)
    address:        optional_text(255) = None

    status:         PropertyStatus | None = None
    is_featured:    bool | None     = None  # solo admin

    # None = no tocar amenidades, [] = eliminar todas, [1,2] = reemplazar
    amenity_ids:    list[CatalogId] | None = Field(None, max_length=100)

    _not_null = field_validator(
        "title", "property_type", "operation_type", "price", "currency",
        "province_id", "city", "status", "is_featured",
        "maintenance_included", "maintenance_currency",
        mode="before",
    )(reject_explicit_null)


# ── Response completo ─────────────────────────────────────────────────────────

class PropertyResponse(BaseModel):
    id:             uuid.UUID
    title:          str
    description:    str | None
    property_type:  PropertyType
    operation_type: OperationType
    price:          Decimal
    currency:       Currency

    bedrooms:       int | None
    bathrooms:      int | None
    parking_spots:  int | None
    area_m2:        Decimal | None
    floors:         int | None
    year_built:     int | None
    furnished:            bool | None
    maintenance_included: bool
    maintenance_fee:      Decimal | None
    maintenance_currency: Currency
    is_direct:            bool

    country:        str
    city:           str
    address:        str | None
    latitude:       float | None
    longitude:      float | None
    province:       ProvinceResponse
    sector:         SectorResponse | None

    status:         PropertyStatus
    is_featured:    bool
    published_at:   datetime | None
    documents_reviewed: bool

    images:         list[PropertyImageEmbed]
    amenities:      list[AmenityResponse]

    model_config = {"from_attributes": True}


# ── Detalle: agrega contacto y permisos ───────────────────────────────────────

class PropertyContact(BaseModel):
    """Datos públicos de quien publica."""
    name:        str
    role:        Literal["agent", "owner"]
    phone:       str | None
    agency_name: str | None = None
    agent_id:    uuid.UUID | None = None  # solo los agentes tienen página pública


class PropertyDetailResponse(PropertyResponse):
    contact:  PropertyContact | None = None
    can_edit: bool                   = False
    suspension_reason: str | None    = None  # solo para quien puede editarla


# ── Item en listado (más ligero, sin descripción larga) ───────────────────────

class PropertyListItem(BaseModel):
    id:             uuid.UUID
    title:          str
    property_type:  PropertyType
    operation_type: OperationType
    price:          Decimal
    currency:       Currency
    bedrooms:       int | None
    bathrooms:      int | None
    area_m2:        Decimal | None
    province:       ProvinceResponse
    sector:         SectorResponse | None
    is_featured:    bool
    is_direct:      bool
    published_at:   datetime | None
    documents_reviewed: bool
    cover_image:    str | None      = None  # URL de la imagen portada

    model_config = {"from_attributes": True}

    @classmethod
    def from_property(cls, prop) -> "PropertyListItem":
        cover = next((img.cloudinary_url for img in prop.images if img.is_cover), None)
        if not cover and prop.images:
            cover = prop.images[0].cloudinary_url
        return cls(
            id=prop.id,
            title=prop.title,
            property_type=prop.property_type,
            operation_type=prop.operation_type,
            price=prop.price,
            currency=prop.currency,
            bedrooms=prop.bedrooms,
            bathrooms=prop.bathrooms,
            area_m2=prop.area_m2,
            province=prop.province,
            sector=prop.sector,
            is_featured=prop.is_featured,
            is_direct=prop.is_direct,
            published_at=prop.published_at,
            documents_reviewed=prop.documents_reviewed,
            cover_image=cover,
        )


# ── Respuesta paginada ─────────────────────────────────────────────────────────

class PropertyPageResponse(BaseModel):
    items:    list[PropertyListItem]
    total:    int
    page:     int
    limit:    int
    pages:    int
    has_next: bool
    has_prev: bool


# ── Mapa ───────────────────────────────────────────────────────────────────────

class PropertyMapPoint(BaseModel):
    id:             uuid.UUID
    title:          str
    property_type:  PropertyType
    operation_type: OperationType
    price:          Decimal
    currency:       Currency
    latitude:       float
    longitude:      float
    cover_image:    str | None

    model_config = {"from_attributes": True}


class PropertyMapResponse(BaseModel):
    items:            list[PropertyMapPoint]
    total:            int  # con punto; puede ser mayor que len(items)
    without_location: int  # cumplen los filtros pero no tienen punto


# ── Zonas y mapa del sitio ─────────────────────────────────────────────────────

class ZoneCount(BaseModel):
    """Anuncios activos de una combinación; sector_id null: no indicaron sector."""
    province_id:    int
    sector_id:      int | None
    property_type:  PropertyType
    operation_type: OperationType
    count:          int

    model_config = {"from_attributes": True}


class SitemapEntry(BaseModel):
    id:         uuid.UUID
    updated_at: datetime

    model_config = {"from_attributes": True}


class SitemapResponse(BaseModel):
    properties: list[SitemapEntry]
    agents:     list[uuid.UUID]  # con al menos un anuncio activo


# ── Mis propiedades (panel del agente / propietario) ──────────────────────────

class MyPropertyListItem(PropertyListItem):
    status:     PropertyStatus
    created_at: datetime
    suspension_reason: str | None

    @classmethod
    def from_property(cls, prop) -> "MyPropertyListItem":
        base = PropertyListItem.from_property(prop)
        return cls(**dict(base), status=prop.status, created_at=prop.created_at,
                   suspension_reason=prop.suspension_reason)


class MyPropertyPageResponse(BaseModel):
    items:         list[MyPropertyListItem]
    total:         int
    page:          int
    limit:         int
    pages:         int
    has_next:      bool
    has_prev:      bool
    # Conteo sobre TODAS las propiedades del usuario, no solo la página actual
    status_counts: dict[PropertyStatus, int]


# ── Query params (filtros) ─────────────────────────────────────────────────────

class PropertyFilters(BaseModel):
    q:                 optional_text(100)    = None
    operation_type:    OperationType | None  = None
    property_type:     PropertyType | None   = None
    price_min:         Decimal | None        = None
    price_max:         Decimal | None        = None
    currency:          Currency | None       = None
    province_id:       CatalogId | None = None
    sector_id:         CatalogId | None = None
    bbox:              BoundingBox | None    = Field(None, description="Zona del mapa: oeste,sur,este,norte")
    bedrooms_min:      int | None            = Field(None, ge=0, le=50)
    bathrooms_min:     int | None            = Field(None, ge=0, le=50)
    parking_spots_min: int | None            = Field(None, ge=0, le=50)
    area_min:          Decimal | None        = None
    area_max:          Decimal | None        = None
    furnished:            bool | None         = None
    maintenance_included: bool | None         = None
    agent_id:             uuid.UUID | None    = None
    direct:               bool | None         = Field(None, description="Publicada por su propietario, sin agente")
    amenity_slugs:     list[Text]            = Field(default_factory=list, max_length=100)
    is_featured:       bool | None           = None
    page:              int                   = Field(1, ge=1, le=1_000_000)
    limit:             int                   = Field(20, ge=1, le=100)
    order_by:          str                   = "created_at_desc"
