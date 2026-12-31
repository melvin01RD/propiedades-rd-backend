from __future__ import annotations
import uuid
from datetime import datetime
from pydantic import BaseModel, Field, field_validator
from src.api.schemas.common import BoundingBox, CatalogId, Text, optional_text, reject_explicit_null
from src.persistence.models.property import Currency, PropertyType, OperationType


class AlertFilters(BaseModel):
    """Los mismos de PropertyFilters, sin orden ni página: una alerta es una búsqueda guardada."""
    q:              optional_text(100)   = None
    operation_type: OperationType | None = None
    property_type:  PropertyType | None  = None
    currency:       Currency | None      = None
    price_min:      float | None         = Field(None, ge=0, allow_inf_nan=False)
    price_max:      float | None         = Field(None, ge=0, allow_inf_nan=False)
    province_id:    CatalogId | None = None
    sector_id:      CatalogId | None = None
    bbox:           BoundingBox | None   = None
    bedrooms_min:   int | None           = Field(None, ge=0, le=50)
    bathrooms_min:  int | None           = Field(None, ge=0, le=50)
    area_min:       float | None         = Field(None, ge=0, allow_inf_nan=False)
    area_max:       float | None         = Field(None, ge=0, allow_inf_nan=False)
    furnished:            bool | None    = None
    maintenance_included: bool | None    = None
    direct:               bool | None    = None
    amenity_slugs:  list[Text]           = Field(default_factory=list, max_length=100)


class AlertCreate(BaseModel):
    name:    optional_text(100) = None
    filters: AlertFilters


class AlertUpdate(BaseModel):
    name:      optional_text(100) = None
    is_active: bool | None     = None
    filters:   AlertFilters | None = None

    _not_null = field_validator("is_active", "filters", mode="before")(reject_explicit_null)


class AlertResponse(BaseModel):
    id:                uuid.UUID
    name:              str | None
    filters:           dict
    is_active:         bool
    last_triggered_at: datetime | None
    created_at:        datetime

    model_config = {"from_attributes": True}
