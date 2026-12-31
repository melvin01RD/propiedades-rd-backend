import uuid

import pytest
import pytest_asyncio

from tests.integration.test_property_endpoints import PROPERTY_PAYLOAD, owner_headers  # noqa: F401


@pytest_asyncio.fixture
async def agent(async_client):
    resp = await async_client.post("/auth/register", json={
        "email": f"zona_{uuid.uuid4().hex[:8]}@test.com", "password": "Integration123!", "role": "agent",
    })
    headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    profile = await async_client.post("/agents/me", headers=headers, json={
        "first_name": "Rosa", "last_name": "Mota", "phone": "809-555-0101", "agency_name": "Mota Bienes", "bio": "Hola",
    })
    return headers, profile.json()["id"]


async def publish(client, headers, **data):
    resp = await client.post("/properties", headers=headers, json={**PROPERTY_PAYLOAD, "status": "active", **data})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def test_zone_counts(async_client, owner_headers):  # noqa: F811
    async def count(kind):
        rows = (await async_client.get("/properties/zones")).json()
        return sum(r["count"] for r in rows if r["province_id"] == 7 and r["sector_id"] is None
                   and r["property_type"] == kind and r["operation_type"] == "rent")

    before = await count("farm")
    data = {"province_id": 7, "property_type": "farm", "operation_type": "rent"}
    await publish(async_client, owner_headers, **data)
    await publish(async_client, owner_headers, **data)
    await publish(async_client, owner_headers, **data, status="draft")
    assert await count("farm") == before + 2


async def test_public_agent_page(async_client, agent, owner_headers):  # noqa: F811
    headers, agent_id = agent
    url = f"/agents/{agent_id}"
    assert (await async_client.get(url)).status_code == 404  # todavía sin anuncios

    mine = await publish(async_client, headers)
    await publish(async_client, headers, status="draft")
    await publish(async_client, owner_headers)
    public = (await async_client.get(url)).json()
    assert public["name"] == "Rosa Mota" and public["agency_name"] == "Mota Bienes"
    assert "email" not in public and "user_id" not in public

    listed = (await async_client.get("/properties", params={"agent_id": agent_id})).json()
    assert [p["id"] for p in listed["items"]] == [mine]
    assert (await async_client.get(f"/properties/{mine}")).json()["contact"]["agent_id"] == agent_id

    await async_client.put(f"/properties/{mine}", json={"status": "inactive"}, headers=headers)
    assert (await async_client.get(url)).status_code == 404
    assert (await async_client.get("/agents/no-es-uuid")).status_code == 422


async def test_owners_have_no_public_page(async_client, owner_headers):  # noqa: F811
    prop = await publish(async_client, owner_headers)
    assert (await async_client.get(f"/properties/{prop}")).json()["contact"]["agent_id"] is None


async def test_sitemap_only_has_public_pages(async_client, agent, owner_headers):  # noqa: F811
    headers, agent_id = agent
    visible = await publish(async_client, headers)
    hidden = await publish(async_client, owner_headers, status="draft")
    data = (await async_client.get("/properties/sitemap")).json()
    ids = {p["id"] for p in data["properties"]}
    assert visible in ids and hidden not in ids and agent_id in data["agents"]
