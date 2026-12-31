"""
Fotos de una propiedad (agente, propietario o admin que pueda editarla):

    POST   /properties/{id}/images/ticket     → permiso firmado para subir una foto
    POST   /properties/{id}/images            → registrar la foto ya subida
    PUT    /properties/{id}/images            → reordenar; la primera es la portada
    DELETE /properties/{id}/images/{image_id} → eliminar
"""

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.schemas.image_schemas import ImageCreate, ImageOrder, ImageUploadTicket
from src.api.schemas.property_schemas import PropertyImageEmbed
from src.core.dependencies import get_current_user, get_db
from src.persistence.models.user import User
from src.services.image_service import image_service

router = APIRouter(prefix="/properties/{property_id}/images", tags=["Fotos"])


@router.post("/ticket", response_model=ImageUploadTicket, summary="Permiso para subir una foto")
async def create_ticket(
    property_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await image_service.create_ticket(db, property_id, current_user)


@router.post(
    "", response_model=PropertyImageEmbed, status_code=status.HTTP_201_CREATED,
    summary="Registrar una foto subida",
)
async def add_image(
    property_id: uuid.UUID,
    data: ImageCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await image_service.add(db, property_id, data, current_user)


@router.put("", response_model=list[PropertyImageEmbed], summary="Reordenar fotos")
async def reorder_images(
    property_id: uuid.UUID,
    data: ImageOrder,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await image_service.reorder(db, property_id, data.image_ids, current_user)


@router.delete("/{image_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Eliminar foto")
async def delete_image(
    property_id: uuid.UUID,
    image_id: uuid.UUID,
    tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await image_service.delete(db, property_id, image_id, current_user, tasks)
