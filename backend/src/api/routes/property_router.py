"""
CRUD de propiedades.

Endpoints:
    GET    /properties              → listado con filtros y paginación
    GET    /properties/map          → puntos del mapa, con los mismos filtros
    POST   /properties              → crear propiedad
    GET    /properties/{id}         → detalle
    PUT    /properties/{id}         → actualizar
    DELETE /properties/{id}         → soft delete (status → inactive)
    GET    /properties/me           → mis propiedades activas (agente u owner autenticado)
    GET    /properties/mine         → panel: mis propiedades en cualquier status, paginado
"""

import uuid
from typing import Annotated
from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.dependencies import get_db, get_current_user, get_optional_user
from src.persistence.models.property import PropertyStatus
from src.persistence.models.user import User, UserRole
from src.api.schemas.report_schemas import ReportCreate
from src.core.client_ip import client_ip
from src.services.report_service import report_service
from src.services.property_service import property_service
from src.api.schemas.property_schemas import (
    PropertyCreate,
    PropertyUpdate,
    PropertyResponse,
    PropertyDetailResponse,
    PropertyListItem,
    PropertyPageResponse,
    PropertyFilters,
    PropertyMapResponse,
    SitemapResponse,
    ZoneCount,
    MyPropertyPageResponse,
)

router = APIRouter(prefix="/properties", tags=["Propiedades"])


# ── GET /properties ────────────────────────────────────────────────────────────

@router.get(
    "",
    response_model=PropertyPageResponse,
    summary="Listado de propiedades con filtros",
)
async def list_properties(
    filters: Annotated[PropertyFilters, Query()],
    db: AsyncSession = Depends(get_db),
):
    return await property_service.get_all(db, filters)


# ── GET /properties/map ───────────────────────────────────────────────────────

@router.get(
    "/map",
    response_model=PropertyMapResponse,
    summary="Puntos del mapa (máximo 500, los más recientes)",
)
async def map_properties(
    filters: Annotated[PropertyFilters, Query()],
    db: AsyncSession = Depends(get_db),
):
    return await property_service.get_map(db, filters)


# ── GET /properties/zones y /properties/sitemap ───────────────────────────────

@router.get(
    "/zones",
    response_model=list[ZoneCount],
    summary="Cuántos anuncios activos hay por zona, tipo y operación",
)
async def count_by_zone(db: AsyncSession = Depends(get_db)):
    return await property_service.get_zones(db)


@router.get("/sitemap", response_model=SitemapResponse, summary="Páginas públicas, para los buscadores")
async def sitemap(db: AsyncSession = Depends(get_db)):
    return await property_service.get_sitemap(db)


# ── GET /properties/me ────────────────────────────────────────────────────────

@router.get(
    "/me",
    response_model=list[PropertyListItem],
    summary="Mis propiedades",
)
async def my_properties(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await property_service.get_my_properties(db, current_user)


# ── GET /properties/mine ──────────────────────────────────────────────────────
# Debe ir antes de /{property_id}: si no, "mine" se interpreta como un UUID.

@router.get(
    "/mine",
    response_model=MyPropertyPageResponse,
    summary="Mis propiedades en cualquier estado (panel)",
)
async def my_properties_page(
    page: int = Query(1, ge=1, le=1_000_000),
    limit: int = Query(20, ge=1, le=100),
    status_filter: PropertyStatus | None = Query(None, alias="status"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await property_service.get_my_properties_page(
        db, current_user, page=page, limit=limit, status_filter=status_filter
    )


# ── GET /properties/{id} ───────────────────────────────────────────────────────

@router.get(
    "/{property_id}",
    response_model=PropertyDetailResponse,
    summary="Detalle de una propiedad",
)
async def get_property(
    property_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    return await property_service.get_detail(db, property_id, viewer)


# ── POST /properties/{id}/reports ─────────────────────────────────────────────

@router.post(
    "/{property_id}/reports",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Reportar un anuncio (no requiere cuenta)",
)
async def report_property(
    property_id: uuid.UUID,
    data: ReportCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    await report_service.create(db, property_id, data, viewer, client_ip(request))


# ── POST /properties ───────────────────────────────────────────────────────────

@router.post(
    "",
    response_model=PropertyResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear propiedad",
)
async def create_property(
    data: PropertyCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await property_service.create(db, data, current_user)


# ── PUT /properties/{id} ───────────────────────────────────────────────────────

@router.put(
    "/{property_id}",
    response_model=PropertyResponse,
    summary="Actualizar propiedad",
)
async def update_property(
    property_id: uuid.UUID,
    data: PropertyUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await property_service.update(db, property_id, data, current_user)


# ── DELETE /properties/{id} ────────────────────────────────────────────────────

@router.delete(
    "/{property_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar propiedad (soft delete)",
)
async def delete_property(
    property_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await property_service.delete(db, property_id, current_user)
