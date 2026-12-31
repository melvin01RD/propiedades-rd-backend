from pydantic import BaseModel, field_validator
from typing import Optional
import uuid

from src.api.schemas.common import PersonName, Phone, optional_text, reject_explicit_null


# ── Agent ──────────────────────────────────────────────────────────────────

class AgentProfileResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    first_name: str
    last_name: str
    phone: Optional[str] = None
    license_number: Optional[str] = None
    agency_name: Optional[str] = None
    bio: Optional[str] = None
    avatar_url: Optional[str] = None

    model_config = {"from_attributes": True}


class AgentProfileCreate(BaseModel):
    first_name: PersonName
    last_name: PersonName
    phone: Phone = None
    license_number: optional_text(50) = None
    agency_name: optional_text(150) = None
    bio: optional_text(2000) = None


class AgentProfileUpdate(BaseModel):
    first_name: Optional[PersonName] = None
    last_name: Optional[PersonName] = None
    phone: Phone = None
    license_number: optional_text(50) = None
    agency_name: optional_text(150) = None
    bio: optional_text(2000) = None

    _not_null = field_validator("first_name", "last_name", mode="before")(reject_explicit_null)


# ── Owner ──────────────────────────────────────────────────────────────────

class OwnerProfileResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    first_name: str
    last_name: str
    phone: Optional[str] = None
    avatar_url: Optional[str] = None

    model_config = {"from_attributes": True}


class OwnerProfileCreate(BaseModel):
    first_name: PersonName
    last_name: PersonName
    phone: Phone = None


class OwnerProfileUpdate(BaseModel):
    first_name: Optional[PersonName] = None
    last_name: Optional[PersonName] = None
    phone: Phone = None

    _not_null = field_validator("first_name", "last_name", mode="before")(reject_explicit_null)


class PublicAgentResponse(BaseModel):
    """Página pública del agente. Sin correo: el contacto es por WhatsApp."""
    id:             uuid.UUID
    name:           str
    agency_name:    str | None
    license_number: str | None
    bio:            str | None
    phone:          str | None
    avatar_url:     str | None
