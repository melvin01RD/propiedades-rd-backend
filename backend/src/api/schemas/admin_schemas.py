import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

from src.api.schemas.common import Text, reject_explicit_null
from src.persistence.models.property import Currency, OperationType, PropertyStatus
from src.persistence.models.report import ReportReason, ReportStatus


class AdminProperty(BaseModel):
    id:                 uuid.UUID
    title:              str
    status:             PropertyStatus
    price:              Decimal
    currency:           Currency
    operation_type:     OperationType
    is_featured:        bool
    documents_reviewed: bool
    suspension_reason:  str | None
    publisher_name:     str
    publisher_phone:    str | None
    publisher_email:    str
    open_reports:       int
    created_at:         datetime


class AdminPropertyPage(BaseModel):
    items: list[AdminProperty]
    total: int
    page:  int
    pages: int


class AdminPropertyUpdate(BaseModel):
    is_featured:        bool | None = None
    documents_reviewed: bool | None = None
    # Con motivo se suspende; en null se levanta la suspensión
    suspension_reason:  Annotated[Text, Field(min_length=5, max_length=500)] | None = None

    _not_null = field_validator("is_featured", "documents_reviewed", mode="before")(reject_explicit_null)


class AdminReport(BaseModel):
    id:         uuid.UUID
    reason:     ReportReason
    details:    str | None
    status:     ReportStatus
    created_at: datetime
    property:   AdminProperty


class AdminReportPage(BaseModel):
    items: list[AdminReport]
    total: int
    page:  int
    pages: int


class AdminReportUpdate(BaseModel):
    status: Literal[ReportStatus.resolved, ReportStatus.dismissed]
