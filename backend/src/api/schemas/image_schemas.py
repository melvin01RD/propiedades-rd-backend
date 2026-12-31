import uuid

from pydantic import BaseModel, Field


class ImageUploadTicket(BaseModel):
    """El navegador envía `fields` y el archivo (campo `file`) por POST a `upload_url`."""
    upload_url: str
    fields:     dict[str, str]


class ImageCreate(BaseModel):
    """Valores que Cloudinary devuelve al terminar la subida."""
    public_id: str = Field(max_length=255, pattern=r"^[\w/-]+$")
    version:   int = Field(ge=1, le=10**12)
    signature: str = Field(pattern=r"^[0-9a-fA-F]+$", max_length=64)


class ImageOrder(BaseModel):
    """Todas las fotos en el orden deseado. La primera es la portada."""
    image_ids: list[uuid.UUID] = Field(max_length=100)
