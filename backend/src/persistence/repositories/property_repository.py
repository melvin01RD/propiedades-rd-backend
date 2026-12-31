"""
PropertyRepository — acceso centralizado a la tabla properties.

Métodos:
    get_all(db, filters)        → Page[Property] con filtros dinámicos
    get_map_points(db, filters) → MapPoints, solo lo que dibuja el mapa
    get_by_id(db, id)           → Property | None
    create(db, data)            → Property
    update(db, id, data)        → Property | None
    soft_delete(db, id)         → bool
    get_by_agent(db, agent_id)  → list[Property]
    get_by_owner(db, owner_id)  → list[Property]
    get_by_publisher(db, ...)   → Page[Property] en cualquier status
    count_by_status(db, ...)    → dict[PropertyStatus, int]
"""

import uuid
from datetime import datetime
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select, func, and_, or_, case, false
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.persistence.models import (
    Property, PropertyStatus, PropertyType,
    OperationType, Currency, Amenity, PropertyImage, Province, Sector
)
from src.persistence.models.agent import Agent
from src.persistence.models.owner import Owner
from src.persistence.repositories.property_search import text_condition


# ── Filtros ────────────────────────────────────────────────────────────────────

@dataclass
class PropertyFilter:
    # Texto libre
    q: str | None = None

    # Tipo y operación
    operation_type: OperationType | None = None
    property_type:  PropertyType | None  = None

    # Precio
    price_min: float | None = None
    price_max: float | None = None
    currency:  Currency | None = None

    # Ubicación
    province_id: int | None = None
    sector_id:   int | None = None
    bbox: tuple[float, float, float, float] | None = None  # oeste, sur, este, norte

    # Características
    bedrooms_min:     int | None = None
    bathrooms_min:    int | None = None
    parking_spots_min: int | None = None
    area_min:         float | None = None
    area_max:         float | None = None
    agent_id:             uuid.UUID | None = None
    furnished:            bool | None = None
    maintenance_included: bool | None = None
    direct:               bool | None = None  # True: publicada por su propietario

    # Amenidades (lista de slugs: ["piscina", "gimnasio"])
    amenity_slugs: list[str] = field(default_factory=list)

    # Estado y destacados
    status:      PropertyStatus = PropertyStatus.active
    is_featured: bool | None    = None

    # Alertas: publicadas en (after, until], sin las del propio usuario
    published_after:  datetime | None = None
    published_until:  datetime | None = None
    not_published_by: uuid.UUID | None = None

    # Paginación
    page:  int = 1
    limit: int = 20

    # Orden: "price_asc" | "price_desc" | "created_at_desc" | "created_at_asc" | "area_desc"
    order_by: str = "created_at_desc"


# ── Resultado paginado ─────────────────────────────────────────────────────────

@dataclass
class Page:
    items: list[Any]
    total: int
    page:  int
    limit: int

    @property
    def pages(self) -> int:
        return max(1, (self.total + self.limit - 1) // self.limit)

    @property
    def has_next(self) -> bool:
        return self.page < self.pages

    @property
    def has_prev(self) -> bool:
        return self.page > 1


@dataclass
class MapPoints:
    items: list[Any]
    total: int
    without_location: int


# ── Repositorio ────────────────────────────────────────────────────────────────

class PropertyRepository:

    # Relaciones que siempre cargamos junto a la propiedad
    _EAGER = [
        selectinload(Property.province),
        selectinload(Property.sector),
        selectinload(Property.images),
        selectinload(Property.amenities),
    ]

    # ── Lectura ────────────────────────────────────────────────────────────────

    async def get_all(self, db: AsyncSession, filters: PropertyFilter) -> Page:
        """
        Retorna propiedades paginadas aplicando todos los filtros activos.
        Solo aplica condiciones cuyo valor no sea None.
        """
        conditions = self._build_conditions(filters)

        # Query de datos
        stmt = (
            select(Property)
            .where(and_(*conditions))
            .options(*self._EAGER)
            .offset((filters.page - 1) * filters.limit)
            .limit(filters.limit)
            # id desempata: sin él, la paginación puede repetir u omitir filas
            .order_by(*self._resolve_order(filters.order_by), Property.id)
        )

        # Query de conteo (sin paginación ni eager loading)
        count_stmt = (
            select(func.count())
            .select_from(Property)
            .where(and_(*conditions))
        )

        results = await db.execute(stmt)
        total   = await db.scalar(count_stmt)

        return Page(
            items=list(results.scalars().all()),
            total=total or 0,
            page=filters.page,
            limit=filters.limit,
        )

    async def get_map_points(
        self, db: AsyncSession, filters: PropertyFilter, limit: int
    ) -> MapPoints:
        """Mismos filtros que get_all, sin paginar y con solo las columnas del mapa."""
        conditions = self._build_conditions(filters)
        cover = (
            select(PropertyImage.cloudinary_url)
            .where(PropertyImage.property_id == Property.id)
            .order_by(PropertyImage.is_cover.desc(), PropertyImage.sort_order)
            .limit(1)
            .scalar_subquery()
        )
        stmt = (
            select(
                Property.id, Property.title, Property.property_type, Property.operation_type,
                Property.price, Property.currency, Property.latitude, Property.longitude,
                cover.label("cover_image"),
            )
            .where(*conditions, Property.location.is_not(None))
            .order_by(Property.created_at.desc(), Property.id)
            .limit(limit)
        )
        # count(columna) no cuenta los NULL
        count_stmt = select(func.count(), func.count(Property.location)).where(*conditions)

        items = (await db.execute(stmt)).all()
        matching, located = (await db.execute(count_stmt)).one()
        return MapPoints(items=list(items), total=located, without_location=matching - located)

    async def count_by_zone(self, db: AsyncSession) -> list[Any]:
        keys = (Property.province_id, Property.sector_id, Property.property_type, Property.operation_type)
        stmt = (
            select(*keys, func.count().label("count"))
            .where(Property.status == PropertyStatus.active)
            .group_by(*keys)
        )
        return list((await db.execute(stmt)).all())

    async def get_sitemap(self, db: AsyncSession, limit: int) -> tuple[list[Any], list[uuid.UUID]]:
        active = Property.status == PropertyStatus.active
        properties = await db.execute(
            select(Property.id, Property.updated_at).where(active).order_by(Property.updated_at.desc()).limit(limit)
        )
        agents = await db.scalars(select(Property.agent_id).where(active, Property.agent_id.is_not(None)).distinct())
        return list(properties.all()), list(agents)

    async def get_by_id(self, db: AsyncSession, property_id: uuid.UUID) -> Property | None:
        stmt = (
            select(Property)
            .where(Property.id == property_id)
            .options(
                *self._EAGER,
                selectinload(Property.agent),
                selectinload(Property.owner),
            )
        )
        result = await db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_agent(self, db: AsyncSession, agent_id: uuid.UUID) -> list[Property]:
        stmt = (
            select(Property)
            .where(Property.agent_id == agent_id)
            .where(Property.status == PropertyStatus.active)
            .options(*self._EAGER)
            .order_by(Property.created_at.desc())
        )
        result = await db.execute(stmt)
        return list(result.scalars().all())

    async def get_by_owner(self, db: AsyncSession, owner_id: uuid.UUID) -> list[Property]:
        stmt = (
            select(Property)
            .where(Property.owner_id == owner_id)
            .where(Property.status == PropertyStatus.active)
            .options(*self._EAGER)
            .order_by(Property.created_at.desc())
        )
        result = await db.execute(stmt)
        return list(result.scalars().all())

    async def get_by_publisher(
        self,
        db: AsyncSession,
        *,
        agent_id: uuid.UUID | None = None,
        owner_id: uuid.UUID | None = None,
        status: PropertyStatus | None = None,
        page: int = 1,
        limit: int = 20,
    ) -> Page:
        """Propiedades de un publicador en cualquier status (borradores y pausadas incluidas)."""
        conditions = [self._publisher_condition(agent_id, owner_id)]
        if status is not None:
            conditions.append(Property.status == status)

        stmt = (
            select(Property)
            .where(and_(*conditions))
            .options(*self._EAGER)
            # id desempata: sin él, la paginación puede repetir u omitir filas
            .order_by(Property.created_at.desc(), Property.id)
            .offset((page - 1) * limit)
            .limit(limit)
        )
        count_stmt = select(func.count()).select_from(Property).where(and_(*conditions))

        results = await db.execute(stmt)
        total = await db.scalar(count_stmt)
        return Page(items=list(results.scalars().all()), total=total or 0, page=page, limit=limit)

    async def count_by_status(
        self,
        db: AsyncSession,
        *,
        agent_id: uuid.UUID | None = None,
        owner_id: uuid.UUID | None = None,
    ) -> dict[PropertyStatus, int]:
        stmt = (
            select(Property.status, func.count())
            .where(self._publisher_condition(agent_id, owner_id))
            .group_by(Property.status)
        )
        found = {row[0]: row[1] for row in (await db.execute(stmt)).all()}
        return {s: found.get(s, 0) for s in PropertyStatus}

    # ── Escritura ──────────────────────────────────────────────────────────────

    async def create(self, db: AsyncSession, data: dict) -> Property:
        """
        Crea una propiedad. Si `amenity_ids` está en data, carga y asigna las amenidades.
        """
        amenity_ids: list[int] = data.pop("amenity_ids", [])

        prop = Property(**data)

        if amenity_ids:
            prop.amenities = await self._load_amenities(db, amenity_ids)

        db.add(prop)
        await db.flush()      # obtiene el ID antes del commit
        await db.refresh(prop)
        return prop

    async def update(
        self, db: AsyncSession, property_id: uuid.UUID, data: dict
    ) -> Property | None:
        prop = await self.get_by_id(db, property_id)
        if not prop:
            return None

        amenity_ids: list[int] | None = data.pop("amenity_ids", None)

        for key, value in data.items():
            setattr(prop, key, value)

        if amenity_ids is not None:
            prop.amenities = await self._load_amenities(db, amenity_ids)

        await db.flush()
        await db.refresh(prop)
        return prop

    async def soft_delete(self, db: AsyncSession, property_id: uuid.UUID) -> bool:
        """
        No elimina el registro — cambia el status a `inactive`.
        Preserva el historial y los favoritos existentes.
        """
        prop = await self.get_by_id(db, property_id)
        if not prop:
            return False

        prop.status = PropertyStatus.inactive
        await db.flush()
        return True

    # ── Helpers privados ───────────────────────────────────────────────────────

    def _publisher_condition(self, agent_id: uuid.UUID | None, owner_id: uuid.UUID | None):
        if (agent_id is None) == (owner_id is None):
            raise ValueError("Se requiere agent_id u owner_id, exactamente uno")
        if agent_id is not None:
            return Property.agent_id == agent_id
        return Property.owner_id == owner_id

    def _build_conditions(self, filters: PropertyFilter) -> list:
        """Construye la lista de condiciones WHERE de forma dinámica."""
        c = []

        # Siempre filtramos por status
        c.append(Property.status == filters.status)

        if filters.q:
            condition = text_condition(filters.q)
            c.append(condition if condition is not None else false())

        if filters.operation_type:
            c.append(Property.operation_type == filters.operation_type)
        if filters.property_type:
            c.append(Property.property_type == filters.property_type)

        if filters.currency:
            c.append(Property.currency == filters.currency)

        if filters.price_min is not None:
            c.append(Property.price >= filters.price_min)

        if filters.price_max is not None:
            c.append(Property.price <= filters.price_max)

        if filters.province_id is not None:
            c.append(Property.province_id == filters.province_id)

        if filters.sector_id is not None:
            c.append(Property.sector_id == filters.sector_id)

        if filters.bbox is not None:
            # && usa el índice espacial; para un punto equivale a "está dentro"
            c.append(Property.location.op("&&")(func.ST_MakeEnvelope(*filters.bbox, 4326)))

        if filters.bedrooms_min is not None:
            c.append(Property.bedrooms >= filters.bedrooms_min)

        if filters.bathrooms_min is not None:
            c.append(Property.bathrooms >= filters.bathrooms_min)

        if filters.parking_spots_min is not None:
            c.append(Property.parking_spots >= filters.parking_spots_min)

        if filters.area_min is not None:
            c.append(Property.area_m2 >= filters.area_min)

        if filters.area_max is not None:
            c.append(Property.area_m2 <= filters.area_max)

        if filters.agent_id is not None:
            c.append(Property.agent_id == filters.agent_id)

        if filters.furnished is not None:
            c.append(Property.furnished == filters.furnished)

        if filters.maintenance_included is not None:
            c.append(Property.maintenance_included == filters.maintenance_included)

        if filters.direct is not None:
            c.append(Property.owner_id.is_not(None) if filters.direct else Property.owner_id.is_(None))

        if filters.is_featured is not None:
            c.append(Property.is_featured == filters.is_featured)

        if filters.published_after is not None:
            c.append(Property.published_at > filters.published_after)

        if filters.published_until is not None:
            c.append(Property.published_at <= filters.published_until)

        if filters.not_published_by is not None:
            c.append(~or_(
                Property.agent.has(Agent.user_id == filters.not_published_by),
                Property.owner.has(Owner.user_id == filters.not_published_by),
            ))

        if filters.amenity_slugs:
            c.append(self._amenity_subquery(filters.amenity_slugs))

        return c

    def _amenity_subquery(self, slugs: list[str]):
        """
        Subquery: retorna solo propiedades que tengan TODAS las amenidades solicitadas.
        Usa COUNT para asegurar que se cumplen todas (AND, no OR).
        """
        from src.persistence.models.property_amenity import PropertyAmenity

        subq = (
            select(PropertyAmenity.property_id)
            .join(Amenity, Amenity.id == PropertyAmenity.amenity_id)
            .where(Amenity.slug.in_(slugs))
            .group_by(PropertyAmenity.property_id)
            .having(func.count(Amenity.id) == len(slugs))
            .scalar_subquery()
        )
        return Property.id.in_(subq)

    def _resolve_order(self, order_by: str):
        """
        Mapea el string de orden a columnas. Por precio se agrupa primero por
        moneda: comparar 100,000 pesos con 100,000 dólares no tiene sentido.
        """
        by_currency = case((Property.currency == Currency.USD, 0), else_=1)
        options = {
            "price_asc":       (by_currency, Property.price.asc()),
            "price_desc":      (by_currency, Property.price.desc()),
            "created_at_desc": (Property.created_at.desc(),),
            "created_at_asc":  (Property.created_at.asc(),),
            "area_desc":       (Property.area_m2.desc().nulls_last(),),
        }
        return options.get(order_by, options["created_at_desc"])

    async def sector_belongs_to(self, db: AsyncSession, sector_id: int, province_id: int) -> bool:
        stmt = select(Sector.id).where(Sector.id == sector_id, Sector.province_id == province_id)
        return await db.scalar(stmt) is not None

    async def province_exists(self, db: AsyncSession, province_id: int) -> bool:
        return await db.scalar(select(Province.id).where(Province.id == province_id)) is not None

    async def missing_amenities(self, db: AsyncSession, ids: list[int]) -> list[int]:
        found = set((await db.execute(select(Amenity.id).where(Amenity.id.in_(ids)))).scalars())
        return [i for i in ids if i not in found]

    async def _load_amenities(self, db: AsyncSession, ids: list[int]) -> list[Amenity]:
        result = await db.execute(select(Amenity).where(Amenity.id.in_(ids)))
        amenities = list(result.scalars().all())
        if len(amenities) != len(ids):
            found = {a.id for a in amenities}
            missing = [i for i in ids if i not in found]
            raise ValueError(f"Amenidades no encontradas: {missing}")
        return amenities


# Instancia lista para importar en servicios y endpoints
property_repository = PropertyRepository()
