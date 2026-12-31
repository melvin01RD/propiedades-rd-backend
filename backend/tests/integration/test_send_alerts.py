import re
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import select, update

from src.core.email import EmailError, EmailQuotaExceeded
from src.jobs.send_alerts import send_alerts
from src.persistence.models import Alert, Property
from src.persistence.models.owner import Owner
from src.persistence.models.user import User


@pytest_asyncio.fixture
async def world(async_client, db_session, outbox, monkeypatch):
    """Quien publica, quien tiene alertas y una ciudad inventada para no mezclar con otros datos."""
    # Las alertas que ya hubiera en la base no participan; se revierte al terminar
    await db_session.execute(update(Alert).values(is_active=False))
    # El rollback del test debe deshacerlo todo
    monkeypatch.setattr(db_session, "commit", db_session.flush)

    class World:
        city = f"Alerta{uuid.uuid4().hex[:8]}"

        async def person(self, verified=True):
            address = f"alerta_{uuid.uuid4().hex[:8]}@test.com"
            resp = await async_client.post("/auth/register", json={
                "email": address, "password": "Integration123!", "role": "owner",
            })
            user = (await db_session.execute(select(User).where(User.email == address))).scalar_one()
            db_session.add(Owner(user=user, first_name="Ana", last_name="P", phone="809-555-0100"))
            user.email_verified_at = datetime.now(timezone.utc) if verified else None
            await db_session.flush()
            outbox.clear()
            return address, {"Authorization": f"Bearer {resp.json()['access_token']}"}

        async def alert(self, headers, name="Mi búsqueda", **filters):
            resp = await async_client.post("/alerts", headers=headers, json={"name": name, "filters": {"q": self.city, **filters}})
            assert resp.status_code == 201, resp.text
            return resp.json()

        async def publish(self, headers, **data):
            resp = await async_client.post("/properties", headers=headers, json={
                "title": "Casa <b>nueva</b>", "property_type": "house", "operation_type": "sale", "price": "150000",
                "currency": "USD", "province_id": 1, "city": self.city, "status": "active", **data,
            })
            assert resp.status_code == 201, resp.text
            return resp.json()["id"]

        async def run(self, days=0):
            outbox.clear()
            result = await send_alerts(db_session, datetime.now(timezone.utc) + timedelta(days=days))
            return result, outbox

    return World()


async def test_new_property_is_announced_once(async_client, world):
    _, seller = await world.person()
    address, buyer = await world.person()
    before = await world.publish(seller)  # anterior a la alerta
    await world.alert(buyer, "Casas en <mi zona>")
    new = await world.publish(seller)

    result, sent = await world.run()
    assert result == (1, 0)
    [email] = sent
    assert email.to == address and email.subject == "1 propiedad nueva en «Casas en <mi zona>»"
    assert new in email.html and before not in email.html
    assert "US$150,000" in email.text
    assert "<b>nueva</b>" not in email.html and "&lt;mi zona&gt;" in email.html
    assert "List-Unsubscribe" in email.headers

    assert (await world.run(days=1))[0] == (0, 0)


async def test_one_email_per_person(world):
    _, seller = await world.person()
    _, buyer = await world.person()
    await world.alert(buyer, "Todas")
    await world.alert(buyer, "Baratas", price_max=1000)
    await world.alert(buyer, "Casas", property_type="house")
    for _ in range(7):
        await world.publish(seller)
    _, [email] = await world.run()
    assert email.subject == "14 propiedades nuevas en tus alertas"
    assert "Baratas" not in email.html and "Ver 2 más" in email.html


async def test_draft_is_new_when_published_and_relisting_is_not(async_client, world):
    _, seller = await world.person()
    _, buyer = await world.person()
    draft = await world.publish(seller, status="draft")
    await world.alert(buyer)
    assert (await world.run())[0] == (0, 0)

    async def set_status(value):
        assert (await async_client.put(f"/properties/{draft}", json={"status": value}, headers=seller)).status_code == 200

    await set_status("active")
    assert (await world.run())[0] == (1, 0)
    await set_status("inactive")
    await set_status("active")
    assert (await world.run(days=1))[0] == (0, 0)


async def test_who_does_not_receive(async_client, world):
    _, seller = await world.person()
    _, unverified = await world.person(verified=False)
    _, paused = await world.person()
    await world.alert(unverified)
    alert = await world.alert(paused)
    await async_client.put(f"/alerts/{alert['id']}", json={"is_active": False}, headers=paused)
    await world.alert(seller)  # sus propias publicaciones no son noticia
    await world.publish(seller)
    assert (await world.run())[0] == (0, 0)


async def test_unsubscribe_link_pauses_everything(async_client, world):
    _, seller = await world.person()
    _, buyer = await world.person()
    await world.alert(buyer)
    await world.alert(buyer, "Otra")
    await world.publish(seller)
    _, [email] = await world.run()
    token = re.search(r"baja-alertas\?token=([\w.-]+)", email.text).group(1)
    assert (await async_client.post("/alerts/unsubscribe", json={"token": token})).status_code == 204
    # populate_existing: el UPDATE masivo no pasa por los objetos en memoria
    alerts = (await async_client.get("/alerts", headers=buyer)).json()
    assert [a["is_active"] for a in alerts] == [False, False]


@pytest.mark.parametrize("error, attempts", [(EmailError("x"), 2), (EmailQuotaExceeded("daily_quota_exceeded"), 1)])
async def test_failures_are_retried_next_time(world, monkeypatch, error, attempts, outbox):
    from src.jobs import send_alerts as job
    _, seller = await world.person()
    for _ in range(2):
        await world.alert((await world.person())[1])
    await world.publish(seller)

    works, calls = job.deliver, []

    async def broken(email):
        calls.append(email)
        raise error

    monkeypatch.setattr(job, "deliver", broken)
    assert (await world.run())[0] == (0, attempts)
    monkeypatch.setattr(job, "deliver", works)
    assert (await world.run())[0] == (2, 0)


async def test_alert_keeps_every_search_filter(async_client, world):
    _, buyer = await world.person()
    filters = {
        "operation_type": "sale", "property_type": "house", "currency": "DOP", "price_max": 9000000.0,
        "bbox": "-70.05,18.4,-69.75,18.6", "area_min": 50.0, "bedrooms_min": 2, "amenity_slugs": ["piscina"],
    }
    alert = await world.alert(buyer, **filters)
    assert alert["filters"] == {"q": world.city, **filters}


async def test_alert_limit(async_client, world):
    _, buyer = await world.person()
    for _ in range(10):
        await world.alert(buyer)
    resp = await async_client.post("/alerts", headers=buyer, json={"filters": {}})
    assert resp.status_code == 409
