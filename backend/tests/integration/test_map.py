"""Punto de la propiedad, búsqueda por zona y GET /properties/map."""

import uuid

import pytest
import pytest_asyncio
from sqlalchemy import select

from src.persistence.models import PropertyImage
from src.persistence.models.owner import Owner
from src.persistence.models.user import User

ALMA_ROSA = {"latitude": 18.4895, "longitude": -69.8560}
SANTIAGO = {"latitude": 19.4517, "longitude": -70.6970}
CAPITAL_BBOX = "-70.05,18.40,-69.75,18.60"


@pytest_asyncio.fixture
async def headers(async_client, db_session):
    email = f"map_{uuid.uuid4().hex[:8]}@test.com"
    resp = await async_client.post("/auth/register", json={
        "email": email, "password": "Integration123!", "role": "owner",
    })
    user = (await db_session.execute(select(User).where(User.email == email))).scalar_one()
    db_session.add(Owner(user=user, first_name="Mapa", last_name="Test", phone="809-555-0100"))
    await db_session.flush()
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture
def create(async_client, headers):
    # city única: aísla estas propiedades de lo que ya haya en la base
    city = f"Mapa{uuid.uuid4().hex[:8]}"

    async def _create(**changes):
        payload = {
            "title": "Propiedad en el mapa", "property_type": "house", "operation_type": "sale",
            "price": "150000", "province_id": 1, "city": city, "status": "active", **changes,
        }
        return await async_client.post("/properties", json=payload, headers=headers)

    _create.city = city
    return _create


async def test_point_is_saved_moved_and_removed(async_client, headers, create):
    created = (await create(**ALMA_ROSA)).json()
    assert (created["latitude"], created["longitude"]) == (18.4895, -69.8560)
    url = f"/properties/{created['id']}"

    # Editar otra cosa no toca el punto
    same = (await async_client.put(url, json={"title": "Otro título"}, headers=headers)).json()
    assert same["latitude"] == 18.4895

    moved = (await async_client.put(url, json=SANTIAGO, headers=headers)).json()
    assert (moved["latitude"], moved["longitude"]) == (19.4517, -70.6970)

    removed = await async_client.put(url, json={"latitude": None, "longitude": None}, headers=headers)
    assert removed.json()["latitude"] is None
    assert (await async_client.get(url)).json()["longitude"] is None


@pytest.mark.parametrize("point", [
    {"latitude": 18.48},                             # falta longitude
    {"latitude": 18.48, "longitude": None},
    {"latitude": -69.9, "longitude": 18.48},         # invertidas
    {"latitude": 40.4, "longitude": -3.7},           # Madrid
])
async def test_invalid_point_is_rejected(async_client, headers, create, point):
    assert (await create(**point)).status_code == 422
    prop = (await create()).json()
    resp = await async_client.put(f"/properties/{prop['id']}", json=point, headers=headers)
    assert resp.status_code == 422


async def test_bbox_filters_the_listing(async_client, create):
    near = (await create(**ALMA_ROSA)).json()["id"]
    await create(**SANTIAGO)
    await create()  # sin punto

    async def ids(**params):
        resp = await async_client.get("/properties", params={"q": create.city, **params})
        return [p["id"] for p in resp.json()["items"]]

    assert len(await ids()) == 3
    assert await ids(bbox=CAPITAL_BBOX) == [near]


@pytest.mark.parametrize("bbox", [
    "", "1,2,3", "a,b,c,d", "-69,18,-70,19", "-70,19,-69,18", "nan,18,-69,19", "-70,18,inf,19", "-200,18,-69,19",
])
async def test_invalid_bbox_is_422(async_client, bbox):
    for path in ("/properties", "/properties/map"):
        assert (await async_client.get(path, params={"bbox": bbox})).status_code == 422


async def test_map_uses_the_same_filters(async_client, db_session, create):
    sale = (await create(**ALMA_ROSA)).json()["id"]
    await create(**SANTIAGO, operation_type="rent")
    await create()
    await create(**ALMA_ROSA, status="draft")  # nunca sale en público
    for order, name in enumerate(["primera", "portada"]):
        db_session.add(PropertyImage(
            property_id=uuid.UUID(sale), cloudinary_url=f"https://x/{name}.jpg",
            cloudinary_public_id=name, sort_order=order, is_cover=name == "portada",
        ))
    await db_session.flush()

    async def fetch(**params):
        resp = await async_client.get("/properties/map", params={"q": create.city, **params})
        assert resp.status_code == 200
        return resp.json()

    everything = await fetch(page=9, limit=1)  # la paginación no aplica
    assert (everything["total"], everything["without_location"], len(everything["items"])) == (2, 1, 2)

    only_sale = await fetch(operation_type="sale")
    assert (only_sale["total"], only_sale["without_location"]) == (1, 1)
    point = only_sale["items"][0]
    assert point["id"] == sale and point["latitude"] == 18.4895
    assert point["cover_image"] == "https://x/portada.jpg"

    zone = await fetch(bbox=CAPITAL_BBOX)
    assert (zone["total"], zone["without_location"]) == (1, 0)
