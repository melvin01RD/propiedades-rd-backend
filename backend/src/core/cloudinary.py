"""
Subida de fotos a Cloudinary sin que el secreto salga del backend:

1. La API firma los parámetros exactos de una subida (upload_ticket).
2. El navegador sube el archivo directo a Cloudinary con esa firma.
3. Cloudinary responde con otra firma, y la API la comprueba antes de guardar la
   foto (is_authentic). Así nadie puede registrar una imagen que no subió.

https://cloudinary.com/documentation/authentication_signatures
"""

import hashlib
import logging
import re
import secrets
import time
from dataclasses import dataclass, field

import httpx

logger = logging.getLogger("propiedades_rd.cloudinary")

_URL = re.compile(r"^cloudinary://(?P<key>\d+):(?P<secret>[^:@\s<>]+)@(?P<cloud>[\w-]+)$")

# Se aplican al guardar: todo queda en JPG, con un tamaño razonable y sin los
# metadatos del teléfono, que pueden incluir la ubicación exacta.
_STORED_FORMAT = "jpg"
_INCOMING_TRANSFORMATION = "c_limit,h_2000,w_2000"
_ALLOWED_FORMATS = "avif,heic,heif,jpg,png,webp"


@dataclass(frozen=True)
class Cloudinary:
    cloud_name: str
    api_key: str
    api_secret: str = field(repr=False)

    @classmethod
    def from_url(cls, url: str) -> "Cloudinary | None":
        """None si no está configurado o quedó el valor de ejemplo."""
        match = _URL.match(url.strip())
        return cls(match["cloud"], match["key"], match["secret"]) if match else None

    def sign(self, params: dict[str, str | int], algorithm: str = "sha1") -> str:
        payload = "&".join(f"{key}={params[key]}" for key in sorted(params))
        return hashlib.new(algorithm, (payload + self.api_secret).encode()).hexdigest()

    def upload_ticket(self, public_id: str) -> tuple[str, dict[str, str]]:
        """(URL, campos del formulario) para subir una sola foto con ese public_id."""
        params = {
            "allowed_formats": _ALLOWED_FORMATS,
            "format": _STORED_FORMAT,
            "overwrite": "false",
            "public_id": public_id,
            "timestamp": str(int(time.time())),
            "transformation": _INCOMING_TRANSFORMATION,
        }
        url = f"https://api.cloudinary.com/v1_1/{self.cloud_name}/image/upload"
        return url, {**params, "api_key": self.api_key, "signature": self.sign(params)}

    def is_authentic(self, public_id: str, version: int, signature: str) -> bool:
        # Cloudinary puede firmar con SHA-1 o SHA-256, según la cuenta
        algorithm = {40: "sha1", 64: "sha256"}.get(len(signature))
        if algorithm is None:
            return False
        expected = self.sign({"public_id": public_id, "version": version}, algorithm)
        return secrets.compare_digest(expected.encode(), signature.lower().encode())

    def delivery_url(self, public_id: str, version: int) -> str:
        return (
            f"https://res.cloudinary.com/{self.cloud_name}/image/upload/"
            f"v{version}/{public_id}.{_STORED_FORMAT}"
        )

    async def destroy(self, public_id: str) -> None:
        """Borra el archivo. Si falla solo se registra: la foto ya no está en el anuncio."""
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.post(
                    f"https://api.cloudinary.com/v1_1/{self.cloud_name}/image/destroy",
                    data={"public_id": public_id, "invalidate": "true"},
                    auth=(self.api_key, self.api_secret),
                )
                response.raise_for_status()
        except httpx.HTTPError as exc:
            logger.error(f"No se pudo borrar {public_id} de Cloudinary: {type(exc).__name__}")
