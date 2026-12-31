"""Fotos de una propiedad. Solo quien puede editarla las administra."""

import uuid

from fastapi import BackgroundTasks, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.schemas.image_schemas import ImageCreate, ImageUploadTicket
from src.core.cloudinary import Cloudinary
from src.core.config import get_settings
from src.persistence.models.property import Property
from src.persistence.models.property_image import PropertyImage
from src.persistence.models.user import User
from src.services.property_service import property_service

MAX_IMAGES = 20
_FOLDER = "propiedades-rd"


def _cloudinary() -> Cloudinary:
    client = Cloudinary.from_url(get_settings().cloudinary_url)
    if client is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="La subida de fotos no está configurada",
        )
    return client


def _folder(property_id: uuid.UUID) -> str:
    return f"{_FOLDER}/{property_id}/"


class ImageService:

    async def create_ticket(
        self, db: AsyncSession, property_id: uuid.UUID, user: User
    ) -> ImageUploadTicket:
        client = _cloudinary()
        self._assert_room(await self._editable_images(db, property_id, user))
        url, fields = client.upload_ticket(_folder(property_id) + uuid.uuid4().hex)
        return ImageUploadTicket(upload_url=url, fields=fields)

    async def add(
        self, db: AsyncSession, property_id: uuid.UUID, data: ImageCreate, user: User
    ) -> PropertyImage:
        client = _cloudinary()
        images = await self._editable_images(db, property_id, user)

        belongs = data.public_id.startswith(_folder(property_id))
        if not belongs or not client.is_authentic(data.public_id, data.version, data.signature):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="La foto no se subió correctamente",
            )

        # Reintento de una petición que sí se guardó
        existing = next((i for i in images if i.cloudinary_public_id == data.public_id), None)
        if existing:
            return existing

        self._assert_room(images)
        image = PropertyImage(
            property_id=property_id,
            cloudinary_public_id=data.public_id,
            cloudinary_url=client.delivery_url(data.public_id, data.version),
            is_cover=not images,
            sort_order=len(images),
        )
        db.add(image)
        await db.flush()
        return image

    async def reorder(
        self, db: AsyncSession, property_id: uuid.UUID, image_ids: list[uuid.UUID], user: User
    ) -> list[PropertyImage]:
        by_id = {i.id: i for i in await self._editable_images(db, property_id, user)}
        if len(image_ids) != len(by_id) or set(image_ids) != set(by_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Las fotos cambiaron. Recarga la página e intenta de nuevo.",
            )
        images = [by_id[i] for i in image_ids]
        self._renumber(images)
        await db.flush()
        return images

    async def delete(
        self,
        db: AsyncSession,
        property_id: uuid.UUID,
        image_id: uuid.UUID,
        user: User,
        tasks: BackgroundTasks,
    ) -> None:
        images = await self._editable_images(db, property_id, user)
        image = next((i for i in images if i.id == image_id), None)
        if image is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Foto no encontrada"
            )
        await db.delete(image)
        self._renumber([i for i in images if i is not image])
        # Se confirma antes de borrar el archivo, que no se puede recuperar
        await db.commit()

        client = Cloudinary.from_url(get_settings().cloudinary_url)
        if client:
            tasks.add_task(client.destroy, image.cloudinary_public_id)

    async def _editable_images(
        self, db: AsyncSession, property_id: uuid.UUID, user: User
    ) -> list[PropertyImage]:
        """Fotos en orden, con la propiedad bloqueada para que dos subidas no se pisen."""
        await property_service.get_editable(db, property_id, user)
        await db.execute(select(Property.id).where(Property.id == property_id).with_for_update())
        result = await db.execute(
            select(PropertyImage)
            .where(PropertyImage.property_id == property_id)
            .order_by(PropertyImage.sort_order, PropertyImage.created_at)
        )
        return list(result.scalars())

    def _assert_room(self, images: list[PropertyImage]) -> None:
        if len(images) >= MAX_IMAGES:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Puedes subir hasta {MAX_IMAGES} fotos por propiedad",
            )

    def _renumber(self, images: list[PropertyImage]) -> None:
        for position, image in enumerate(images):
            image.sort_order = position
            image.is_cover = position == 0


image_service = ImageService()
