"""
PropertyService — lógica de negocio para propiedades.

Responsabilidades:
    - Validar que el publicador (agente/owner) tiene perfil completo
    - Asignar agent_id u owner_id según el rol del usuario autenticado
    - Verificar ownership antes de modificar
    - Delegar persistencia al PropertyRepository
"""

import uuid
from datetime import datetime, timezone
from fastapi import HTTPException, status
from geoalchemy2 import WKTElement
from sqlalchemy.ext.asyncio import AsyncSession

from src.persistence.models.property import PropertyStatus, PropertyType
from src.persistence.models.user import User, UserRole
from src.persistence.repositories.property_repository import (
    property_repository, PropertyFilter, Page
)
from src.api.schemas.common import parse_bbox
from src.api.schemas.property_schemas import (
    PropertyCreate, PropertyUpdate, PropertyListItem,
    PropertyContact, PropertyDetailResponse,
    PropertyPageResponse, PropertyFilters,
    MyPropertyListItem, MyPropertyPageResponse,
    PropertyMapPoint, PropertyMapResponse,
    SitemapEntry, SitemapResponse, ZoneCount,
)

# Más puntos no se distinguen en pantalla y harían pesada la respuesta
MAX_MAP_POINTS = 500

# Google acepta hasta 50,000 direcciones por archivo
MAX_SITEMAP = 40_000

# Datos que no existen en ese tipo: se borran aunque lleguen, ej. al cambiar de casa a terreno
_ROOMS = ("bedrooms",)
_BUILT = ("bedrooms", "bathrooms", "parking_spots", "floors", "year_built", "furnished")
NOT_APPLICABLE = {
    PropertyType.land: _BUILT,
    PropertyType.office: _ROOMS,
    PropertyType.warehouse: _ROOMS,
    PropertyType.commercial: _ROOMS,
}


class PropertyService:

    # ── Listado y detalle ──────────────────────────────────────────────

    async def get_all(
        self, db: AsyncSession, filters: PropertyFilters
    ) -> PropertyPageResponse:
        page = await property_repository.get_all(db, self.to_repo_filter(filters))

        return PropertyPageResponse(
            items=[PropertyListItem.from_property(p) for p in page.items],
            total=page.total,
            page=page.page,
            limit=page.limit,
            pages=page.pages,
            has_next=page.has_next,
            has_prev=page.has_prev,
        )

    async def get_map(self, db: AsyncSession, filters: PropertyFilters) -> PropertyMapResponse:
        """Puntos del mapa con los mismos filtros del listado; ignora página y orden."""
        points = await property_repository.get_map_points(
            db, self.to_repo_filter(filters), limit=MAX_MAP_POINTS
        )
        return PropertyMapResponse(
            items=[PropertyMapPoint.model_validate(p) for p in points.items],
            total=points.total,
            without_location=points.without_location,
        )

    async def get_zones(self, db: AsyncSession) -> list[ZoneCount]:
        return [ZoneCount.model_validate(row) for row in await property_repository.count_by_zone(db)]

    async def get_sitemap(self, db: AsyncSession) -> SitemapResponse:
        properties, agents = await property_repository.get_sitemap(db, MAX_SITEMAP)
        return SitemapResponse(properties=[SitemapEntry.model_validate(p) for p in properties], agents=agents)

    def to_repo_filter(self, filters: PropertyFilters) -> PropertyFilter:
        return PropertyFilter(
            q=filters.q,
            currency=filters.currency,
            operation_type=filters.operation_type,
            property_type=filters.property_type,
            price_min=float(filters.price_min) if filters.price_min else None,
            price_max=float(filters.price_max) if filters.price_max else None,
            province_id=filters.province_id,
            sector_id=filters.sector_id,
            bbox=parse_bbox(filters.bbox) if filters.bbox else None,
            bedrooms_min=filters.bedrooms_min,
            bathrooms_min=filters.bathrooms_min,
            parking_spots_min=filters.parking_spots_min,
            area_min=float(filters.area_min) if filters.area_min else None,
            area_max=float(filters.area_max) if filters.area_max else None,
            agent_id=filters.agent_id,
            furnished=filters.furnished,
            maintenance_included=filters.maintenance_included,
            direct=filters.direct,
            amenity_slugs=list(dict.fromkeys(filters.amenity_slugs)),
            is_featured=filters.is_featured,
            page=filters.page,
            limit=filters.limit,
            order_by=filters.order_by,
        )

    async def get_by_id(self, db: AsyncSession, property_id: uuid.UUID):
        prop = await property_repository.get_by_id(db, property_id)
        if not prop:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Propiedad no encontrada",
            )
        return prop

    async def get_editable(self, db: AsyncSession, property_id: uuid.UUID, user: User):
        """La propiedad, si el usuario puede editarla. 404 o 403 si no."""
        prop = await self.get_by_id(db, property_id)
        self._assert_owner(prop, user)
        return prop

    async def get_detail(
        self, db: AsyncSession, property_id: uuid.UUID, viewer: User | None
    ) -> PropertyDetailResponse:
        """
        Detalle público. Borradores y pausadas solo las ve quien puede editarlas;
        para los demás no existen (404, no 403, para no revelar que están ahí).
        """
        prop = await self.get_by_id(db, property_id)
        can_edit = viewer is not None and self._can_edit(prop, viewer)

        hidden = prop.status in (PropertyStatus.draft, PropertyStatus.inactive)
        if hidden and not can_edit:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Propiedad no encontrada",
            )

        detail = PropertyDetailResponse.model_validate(prop)
        detail.can_edit = can_edit
        if not can_edit:
            detail.suspension_reason = None
        detail.contact = self._contact(prop)
        return detail

    async def get_my_properties(
        self, db: AsyncSession, current_user: User
    ) -> list[PropertyListItem]:
        if current_user.role == UserRole.agent:
            if current_user.agent is None:
                return []
            props = await property_repository.get_by_agent(db, current_user.agent.id)
        elif current_user.role == UserRole.owner:
            if current_user.owner is None:
                return []
            props = await property_repository.get_by_owner(db, current_user.owner.id)
        else:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Solo agentes y propietarios pueden ver sus propiedades",
            )
        return [PropertyListItem.from_property(p) for p in props]

    async def get_my_properties_page(
        self,
        db: AsyncSession,
        current_user: User,
        page: int = 1,
        limit: int = 20,
        status_filter: PropertyStatus | None = None,
    ) -> MyPropertyPageResponse:
        """Listado del panel: todos los status, paginado y con conteos."""
        if current_user.role == UserRole.agent:
            profile, key = current_user.agent, "agent_id"
        elif current_user.role == UserRole.owner:
            profile, key = current_user.owner, "owner_id"
        else:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Solo agentes y propietarios pueden ver sus propiedades",
            )

        # Sin perfil todavía no puede haber publicado nada
        if profile is None:
            return MyPropertyPageResponse(
                items=[], total=0, page=page, limit=limit, pages=1,
                has_next=False, has_prev=page > 1,
                status_counts={s: 0 for s in PropertyStatus},
            )

        publisher = {key: profile.id}
        result = await property_repository.get_by_publisher(
            db, **publisher, status=status_filter, page=page, limit=limit
        )
        counts = await property_repository.count_by_status(db, **publisher)

        return MyPropertyPageResponse(
            items=[MyPropertyListItem.from_property(p) for p in result.items],
            total=result.total,
            page=result.page,
            limit=result.limit,
            pages=result.pages,
            has_next=result.has_next,
            has_prev=result.has_prev,
            status_counts=counts,
        )

    # ── Escritura ──────────────────────────────────────────────────────

    async def create(
        self, db: AsyncSession, data: PropertyCreate, current_user: User
    ):
        payload = data.model_dump()
        payload = self._assign_publisher(payload, current_user)
        if payload["status"] == PropertyStatus.active:
            self._assert_reachable(current_user.agent or current_user.owner)
        await self._validate_catalogs(db, payload)
        self._clear_not_applicable(payload)
        self._set_location(payload)
        self._mark_published(payload)

        prop = await property_repository.create(db, payload)
        return await property_repository.get_by_id(db, prop.id)

    async def update(
        self,
        db: AsyncSession,
        property_id: uuid.UUID,
        data: PropertyUpdate,
        current_user: User,
    ):
        prop = await self.get_by_id(db, property_id)
        self._assert_owner(prop, current_user)

        payload = data.model_dump(exclude_unset=True)
        self._assert_can_feature(prop, payload, current_user)
        # Solo al publicar: los anuncios que ya estaban activos se pueden seguir editando
        if payload.get("status") == PropertyStatus.active and prop.status != PropertyStatus.active:
            self._assert_not_suspended(prop)
            self._assert_reachable(prop.agent or prop.owner)
        await self._validate_catalogs(db, payload, prop)
        self._clear_not_applicable(payload, prop)
        self._fix_maintenance(payload)
        self._set_location(payload)
        self._mark_published(payload, prop)
        self._drop_seal(prop, payload, current_user)
        updated = await property_repository.update(db, property_id, payload)
        return await property_repository.get_by_id(db, updated.id)

    async def delete(
        self, db: AsyncSession, property_id: uuid.UUID, current_user: User
    ) -> None:
        prop = await self.get_by_id(db, property_id)
        self._assert_owner(prop, current_user)
        await property_repository.soft_delete(db, property_id)

    # ── Helpers privados ───────────────────────────────────────────────

    async def _validate_catalogs(self, db: AsyncSession, payload: dict, prop=None) -> None:
        """Provincia, sector y amenidades deben existir y ser coherentes entre sí."""
        def invalid(detail: str) -> HTTPException:
            return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)

        if "province_id" in payload and not await property_repository.province_exists(
            db, payload["province_id"]
        ):
            raise invalid("La provincia no existe")

        if payload.get("sector_id") is not None:
            province_id = payload.get("province_id", prop.province_id if prop else None)
            if not await property_repository.sector_belongs_to(db, payload["sector_id"], province_id):
                raise invalid("El sector no pertenece a la provincia")
        elif (
            prop is not None
            and "sector_id" not in payload
            and payload.get("province_id", prop.province_id) != prop.province_id
        ):
            # Cambió de provincia sin indicar sector: el anterior ya no aplica
            payload["sector_id"] = None

        if payload.get("amenity_ids"):
            payload["amenity_ids"] = list(dict.fromkeys(payload["amenity_ids"]))
            missing = await property_repository.missing_amenities(db, payload["amenity_ids"])
            if missing:
                raise invalid(f"Amenidades no encontradas: {missing}")

    def _clear_not_applicable(self, payload: dict, prop=None) -> None:
        kind = payload.get("property_type", prop.property_type if prop else None)
        payload.update(dict.fromkeys(NOT_APPLICABLE.get(kind, ())))

    def _fix_maintenance(self, payload: dict) -> None:
        """Al editar solo uno de los dos, el otro cede: incluido y con monto no pueden convivir."""
        if payload.get("maintenance_included"):
            payload["maintenance_fee"] = None
        elif payload.get("maintenance_fee") is not None:
            payload["maintenance_included"] = False

    def _set_location(self, payload: dict) -> None:
        """Cambia latitude/longitude por el punto de PostGIS (o None para quitarlo)."""
        if "latitude" not in payload:
            return
        latitude, longitude = payload.pop("latitude"), payload.pop("longitude")
        payload["location"] = (
            None if latitude is None else WKTElement(f"POINT({longitude} {latitude})", srid=4326)
        )

    def _mark_published(self, payload: dict, prop=None) -> None:
        if payload.get("status") == PropertyStatus.active and (prop is None or prop.published_at is None):
            payload["published_at"] = datetime.now(timezone.utc)

    def _assert_reachable(self, publisher) -> None:
        """Un anuncio sin teléfono no sirve: nadie podría contactar a quien publica."""
        if publisher is not None and not publisher.phone:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Agrega tu WhatsApp en Mi perfil antes de publicar",
            )

    def _assert_not_suspended(self, prop) -> None:
        if prop.suspension_reason:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Este anuncio está suspendido: {prop.suspension_reason}",
            )

    def _drop_seal(self, prop, payload: dict, user: User) -> None:
        """
        Los documentos se revisaron para esa propiedad: si su dueño cambia dónde
        está o qué es, el sello ya no vale. Mover el pin no cuenta: es aproximado.
        """
        identity = ("property_type", "province_id", "sector_id", "city", "address")
        if (
            prop.documents_reviewed_at
            and user.role != UserRole.admin
            and any(key in payload and payload[key] != getattr(prop, key) for key in identity)
        ):
            payload["documents_reviewed_at"] = None

    def _assert_can_feature(self, prop, payload: dict, current_user: User) -> None:
        wanted = payload.get("is_featured", prop.is_featured)
        if wanted != prop.is_featured and current_user.role != UserRole.admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Solo un administrador puede destacar propiedades",
            )

    def _assign_publisher(self, payload: dict, current_user: User) -> dict:
        """Asigna agent_id u owner_id según el rol. Nunca ambos."""
        if current_user.role == UserRole.agent:
            if current_user.agent is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="El usuario no tiene perfil de agente",
                )
            payload["agent_id"] = current_user.agent.id

        elif current_user.role == UserRole.owner:
            if current_user.owner is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="El usuario no tiene perfil de propietario",
                )
            payload["owner_id"] = current_user.owner.id

        elif current_user.role == UserRole.admin:
            # Admin puede crear en nombre de cualquiera
            # agent_id u owner_id deben venir explícitos en el payload
            if not payload.get("agent_id") and not payload.get("owner_id"):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Admin debe especificar agent_id u owner_id al crear una propiedad",
                )
        return payload

    def _contact(self, prop) -> PropertyContact | None:
        publisher = prop.agent or prop.owner
        if publisher is None:
            return None
        is_agent = prop.agent is not None
        return PropertyContact(
            name=f"{publisher.first_name} {publisher.last_name}".strip(),
            role="agent" if is_agent else "owner",
            phone=publisher.phone or None,
            agency_name=(publisher.agency_name or None) if is_agent else None,
            agent_id=publisher.id if is_agent else None,
        )

    def _can_edit(self, prop, user: User) -> bool:
        try:
            self._assert_owner(prop, user)
        except HTTPException:
            return False
        return True

    def _assert_owner(self, prop, current_user: User) -> None:
        """Verifica que el usuario sea dueño de la propiedad o admin."""
        if current_user.role == UserRole.admin:
            return
        if current_user.role == UserRole.agent:
            if current_user.agent is None or prop.agent_id != current_user.agent.id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="No tienes permiso para modificar esta propiedad",
                )
        elif current_user.role == UserRole.owner:
            if current_user.owner is None or prop.owner_id != current_user.owner.id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="No tienes permiso para modificar esta propiedad",
                )


# Instancia singleton
property_service = PropertyService()
