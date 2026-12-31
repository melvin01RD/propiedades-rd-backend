import uuid

import pytest
import pytest_asyncio
from sqlalchemy import select

from src.jobs.make_admin import make_admin
from src.persistence.models.user import User
from tests.integration.test_property_endpoints import PROPERTY_PAYLOAD, owner_headers  # noqa: F401


@pytest_asyncio.fixture
async def admin(async_client, db_session, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    email, password = f"admin_{uuid.uuid4().hex[:8]}@test.com", "Integration123!"
    old = await async_client.post("/auth/register", json={"email": email, "password": password, "role": "owner"})
    assert "Listo" in await make_admin(db_session, email.upper())
    assert "ya es" in await make_admin(db_session, email)
    # El token anterior, sin el rol nuevo, deja de servir
    stale = {"Authorization": f"Bearer {old.json()['access_token']}"}
    assert (await async_client.get("/auth/me", headers=stale)).status_code == 401
    fresh = await async_client.post("/auth/login", json={"email": email, "password": password})
    return {"Authorization": f"Bearer {fresh.json()['access_token']}"}


@pytest.fixture
def prop(async_client, owner_headers):  # noqa: F811
    async def _create(**data):
        return (await async_client.post("/properties", headers=owner_headers, json={**PROPERTY_PAYLOAD, "status": "active", **data})).json()
    return _create


async def test_only_admins_get_in(async_client, owner_headers):  # noqa: F811
    some = uuid.uuid4()
    calls = [
        ("GET", "/admin/properties"), ("PUT", f"/admin/properties/{some}"),
        ("GET", "/admin/reports"), ("PUT", f"/admin/reports/{some}"),
    ]
    for method, url in calls:
        assert (await async_client.request(method, url, json={}, headers=owner_headers)).status_code == 403
        assert (await async_client.request(method, url, json={})).status_code == 401


async def test_make_admin_refuses_publishers(db_session, async_client, owner_headers, prop):  # noqa: F811
    await prop()
    email = (await async_client.get("/auth/me", headers=owner_headers)).json()["email"]
    with pytest.raises(ValueError, match="otra cuenta"):
        await make_admin(db_session, email)
    with pytest.raises(ValueError, match="No hay ninguna cuenta"):
        await make_admin(db_session, "nadie@test.com")


async def test_suspend_and_lift(async_client, admin, owner_headers, prop, outbox):  # noqa: F811
    item = await prop(title="Casa <rara>")
    url, public = f"/admin/properties/{item['id']}", f"/properties/{item['id']}"
    outbox.clear()
    assert (await async_client.put(url, json={"suspension_reason": "no"}, headers=admin)).status_code == 422
    suspended = (await async_client.put(url, json={"suspension_reason": "Las fotos no son de la casa"}, headers=admin)).json()
    assert suspended["status"] == "inactive"
    [email] = outbox
    assert "Las fotos no son de la casa" in email.text and "Casa <rara>" in email.text and "<rara>" not in email.html

    assert (await async_client.get(public)).status_code == 404
    mine = (await async_client.get(public, headers=owner_headers)).json()
    assert mine["suspension_reason"] == "Las fotos no son de la casa"
    blocked = await async_client.put(public, json={"status": "active"}, headers=owner_headers)
    assert blocked.status_code == 409 and "suspendido" in blocked.json()["error"]["message"]
    assert (await async_client.put(public, json={"title": "La puedo corregir"}, headers=owner_headers)).status_code == 200

    lifted = (await async_client.put(url, json={"suspension_reason": None}, headers=admin)).json()
    assert lifted["status"] == "inactive" and lifted["suspension_reason"] is None and len(outbox) == 1
    assert (await async_client.put(public, json={"status": "active"}, headers=owner_headers)).status_code == 200


async def test_seal_belongs_to_that_property(async_client, admin, owner_headers, prop):  # noqa: F811
    item = await prop(address="Calle 1")
    admin_url, url = f"/admin/properties/{item['id']}", f"/properties/{item['id']}"

    async def seal(value=True):
        return (await async_client.put(admin_url, json={"documents_reviewed": value}, headers=admin)).json()["documents_reviewed"]

    async def edit(**data):
        return (await async_client.put(url, json=data, headers=owner_headers)).json()["documents_reviewed"]

    assert await seal() is True
    assert (await async_client.get(url)).json()["documents_reviewed"] is True
    assert await edit(price="99000", description="Nueva", address="Calle 1") is True
    assert await edit(address="Calle 2") is False
    assert await seal() is True and await seal(False) is False
    # El dueño no puede ponérselo
    assert await edit(documents_reviewed=True, documents_reviewed_at="2026-01-01T00:00:00Z") is False


async def test_reports_queue(async_client, admin, prop):
    item = await prop()
    await async_client.post(f"/properties/{item['id']}/reports", json={"reason": "fake", "details": "Estafa"})

    async def pending():
        page = (await async_client.get("/admin/reports", headers=admin)).json()
        last = (await async_client.get("/admin/reports", params={"page": page["pages"]}, headers=admin)).json()
        return [r for r in last["items"] if r["property"]["id"] == item["id"]]

    [report] = await pending()
    assert report["details"] == "Estafa" and report["property"]["open_reports"] == 1
    assert report["property"]["publisher_phone"] and "@" in report["property"]["publisher_email"]
    url = f"/admin/reports/{report['id']}"
    assert (await async_client.put(url, json={"status": "open"}, headers=admin)).status_code == 422
    assert (await async_client.put(url, json={"status": "dismissed"}, headers=admin)).status_code == 204
    assert await pending() == []
    assert (await async_client.put(f"/admin/reports/{uuid.uuid4()}", json={"status": "resolved"}, headers=admin)).status_code == 404


async def test_admin_search_and_feature(async_client, admin, prop):
    city = f"Admin{uuid.uuid4().hex[:8]}"
    draft = await prop(city=city, status="draft")
    active = await prop(city=city)

    async def ids(**params):
        return {p["id"] for p in (await async_client.get("/admin/properties", params={"q": city, **params}, headers=admin)).json()["items"]}

    assert await ids() == {draft["id"], active["id"]}
    assert await ids(status="draft") == {draft["id"]}
    featured = await async_client.put(f"/admin/properties/{active['id']}", json={"is_featured": True}, headers=admin)
    assert featured.json()["is_featured"] is True
    listed = (await async_client.get("/properties", params={"q": city, "is_featured": True})).json()
    assert [p["id"] for p in listed["items"]] == [active["id"]]
