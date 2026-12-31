import uuid

import pytest

from src.persistence.models.agent import Agent
from src.persistence.models.property import PropertyType
from src.persistence.models.user import User
from sqlalchemy import select
from tests.integration.test_property_endpoints import PROPERTY_PAYLOAD, owner_headers  # noqa: F401


@pytest.fixture
def publish(async_client, owner_headers):  # noqa: F811
    city = f"Tipos{uuid.uuid4().hex[:8]}"

    async def _publish(headers=owner_headers, **data):
        return await async_client.post("/properties", headers=headers, json={
            **PROPERTY_PAYLOAD, "city": city, "status": "active", **data,
        })

    async def ids(**params):
        resp = await async_client.get("/properties", params={"q": city, **params})
        assert resp.status_code == 200, resp.text
        return {p["id"] for p in resp.json()["items"]}

    _publish.ids = ids
    _publish.city = city
    return _publish


@pytest.mark.parametrize("kind", [t.value for t in PropertyType])
async def test_every_type_can_be_published_and_found(publish, kind):
    created = await publish(property_type=kind)
    assert created.status_code == 201, created.text
    assert await publish.ids(property_type=kind) == {created.json()["id"]}


async def test_land_has_no_rooms(async_client, publish, owner_headers):  # noqa: F811
    house = {"bedrooms": 3, "bathrooms": 2, "parking_spots": 1, "floors": 2, "year_built": 2010, "furnished": True, "area_m2": "500"}
    land = (await publish(property_type="land", **house)).json()
    assert land["bedrooms"] is None and land["furnished"] is None and land["area_m2"] == "500.00"

    prop = (await publish(**house)).json()
    assert prop["bedrooms"] == 3
    changed = (await async_client.put(f"/properties/{prop['id']}", json={"property_type": "land"}, headers=owner_headers)).json()
    assert changed["bedrooms"] is None and changed["year_built"] is None


async def test_maintenance(async_client, publish, owner_headers):  # noqa: F811
    both = await publish(maintenance_included=True, maintenance_fee="3000")
    assert both.status_code == 422
    prop = (await publish(maintenance_fee="3500")).json()
    assert (prop["maintenance_fee"], prop["maintenance_currency"], prop["maintenance_included"]) == ("3500.00", "DOP", False)

    async def edit(**data):
        return (await async_client.put(f"/properties/{prop['id']}", json=data, headers=owner_headers)).json()

    assert (await edit(title="Otro título"))["maintenance_fee"] == "3500.00"
    included = await edit(maintenance_included=True)
    assert included["maintenance_fee"] is None
    assert await publish.ids(maintenance_included="true") == {prop["id"]}
    assert (await edit(maintenance_fee="20", maintenance_currency="USD"))["maintenance_included"] is False


async def test_furnished_and_direct_filters(async_client, db_session, publish):
    email = f"agente_{uuid.uuid4().hex[:8]}@test.com"
    resp = await async_client.post("/auth/register", json={"email": email, "password": "Integration123!", "role": "agent"})
    user = (await db_session.execute(select(User).where(User.email == email))).scalar_one()
    db_session.add(Agent(user=user, first_name="A", last_name="G", phone="809-555-0100"))
    await db_session.flush()
    agent = {"Authorization": f"Bearer {resp.json()['access_token']}"}

    direct = (await publish(furnished=True)).json()
    brokered = (await publish(headers=agent, furnished=False)).json()
    unknown = (await publish()).json()
    assert direct["is_direct"] is True and brokered["is_direct"] is False
    assert await publish.ids(furnished="true") == {direct["id"]}
    assert await publish.ids(furnished="false") == {brokered["id"]}
    assert await publish.ids(direct="true") == {direct["id"], unknown["id"]}


async def test_type_words_in_search(async_client, publish):
    land = (await publish(property_type="land", title="Buena esquina")).json()["id"]
    await publish(title="Casa con patio")
    for words in ("solares", "terreno"):
        resp = await async_client.get("/properties", params={"q": f"{words} {publish.city}"})
        assert [p["id"] for p in resp.json()["items"]] == [land]
