"""WhatsApp obligatorio para publicar y reportes de anuncios."""

import uuid

import pytest
import pytest_asyncio
from sqlalchemy import select

from src.persistence.models import PropertyReport
from tests.integration.test_property_endpoints import PROPERTY_PAYLOAD


@pytest_asyncio.fixture
async def headers(async_client):
    resp = await async_client.post("/auth/register", json={
        "email": f"contacto_{uuid.uuid4().hex[:8]}@test.com", "password": "Integration123!", "role": "owner",
    })
    result = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    await async_client.post("/owners/me", json={"first_name": "Ana", "last_name": "P"}, headers=result)
    return result


@pytest.fixture
def publish(async_client, headers):
    async def _publish(status="active"):
        return await async_client.post("/properties", json={**PROPERTY_PAYLOAD, "status": status}, headers=headers)
    return _publish


async def add_phone(client, headers, phone="809-555-1234"):
    return await client.put("/owners/me", json={"phone": phone}, headers=headers)


async def test_phone_is_required_to_publish(async_client, headers, publish):
    blocked = await publish()
    assert blocked.status_code == 409 and "WhatsApp" in blocked.json()["error"]["message"]
    draft = (await publish("draft")).json()
    assert draft["published_at"] is None
    url = f"/properties/{draft['id']}"
    assert (await async_client.put(url, json={"title": "Se puede editar"}, headers=headers)).status_code == 200
    assert (await async_client.put(url, json={"status": "active"}, headers=headers)).status_code == 409

    await add_phone(async_client, headers)
    published = await async_client.put(url, json={"status": "active"}, headers=headers)
    assert published.status_code == 200 and published.json()["published_at"]

    # Con anuncios activos se cambia, pero no se quita
    assert (await add_phone(async_client, headers, "")).status_code == 409
    assert (await add_phone(async_client, headers, "829-555-9999")).status_code == 200
    await async_client.put(url, json={"status": "inactive"}, headers=headers)
    assert (await add_phone(async_client, headers, "")).status_code == 200


async def test_anyone_can_report_once(async_client, db_session, headers, publish):
    await add_phone(async_client, headers)
    prop = (await publish()).json()["id"]
    url = f"/properties/{prop}/reports"

    async def saved():
        return (await db_session.execute(select(PropertyReport).where(PropertyReport.property_id == uuid.UUID(prop)))).scalars().all()

    for _ in range(2):
        assert (await async_client.post(url, json={"reason": "fake", "details": " Las fotos son de otro sitio "})).status_code == 204
    [report] = await saved()
    assert report.details == "Las fotos son de otro sitio" and report.reporter_id is None and report.status.value == "open"

    assert (await async_client.post(url, json={"reason": "duplicate"}, headers=headers)).status_code == 204
    assert len(await saved()) == 2


async def test_reports_are_limited(async_client, headers, publish):
    await add_phone(async_client, headers)
    codes = [
        (await async_client.post(f"/properties/{(await publish()).json()['id']}/reports", json={"reason": "fake"})).status_code
        for _ in range(6)
    ]
    assert codes == [204] * 5 + [429]


async def test_hidden_or_invalid_reports(async_client, headers, publish):
    draft = (await publish("draft")).json()["id"]
    assert (await async_client.post(f"/properties/{draft}/reports", json={"reason": "fake"})).status_code == 404
    assert (await async_client.post(f"/properties/{uuid.uuid4()}/reports", json={"reason": "fake"})).status_code == 404
    for body in ({}, {"reason": "x"}, {"reason": "other"}, {"reason": "other", "details": "  "}, {"reason": "fake", "details": "a" * 1001}):
        assert (await async_client.post(f"/properties/{draft}/reports", json=body)).status_code == 422
