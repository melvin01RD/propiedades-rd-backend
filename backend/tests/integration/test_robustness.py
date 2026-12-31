"""Datos inválidos deben responder 4xx con mensaje, nunca 500 ni aceptarse en silencio."""

import pytest
from unittest.mock import patch

from tests.integration.test_property_endpoints import (  # noqa: F401 — fixtures
    PROPERTY_PAYLOAD, owner_headers, test_property,
)

PASSWORD = "Prueba123!"


async def register(client, email, role="owner", password=PASSWORD):
    return await client.post("/auth/register", json={"email": email, "password": password, "role": role})


async def two_sectors(client):
    """Un sector y una provincia distinta a la suya."""
    for province in (await client.get("/catalogs/provinces")).json():
        sectors = (await client.get(f"/catalogs/provinces/{province['id']}/sectors")).json()
        if sectors:
            other = 1 if province["id"] != 1 else 2
            return sectors[0]["id"], province["id"], other
    raise AssertionError("El seed no tiene sectores")


class TestEmail:

    @pytest.mark.asyncio
    async def test_case_does_not_matter(self, async_client):
        assert (await register(async_client, "Ana.Perez@Example.com")).status_code == 200
        assert (await register(async_client, "ana.perez@example.com")).status_code == 400
        resp = await async_client.post(
            "/auth/login", json={"email": "ANA.PEREZ@example.com", "password": PASSWORD}
        )
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_account_saved_with_uppercase_can_still_login(self, async_client, db_session):
        from sqlalchemy import text
        await register(async_client, "vieja@example.com")
        await db_session.execute(
            text("UPDATE users SET email = 'Vieja@example.com' WHERE email = 'vieja@example.com'")
        )
        resp = await async_client.post(
            "/auth/login", json={"email": "Vieja@example.com", "password": PASSWORD}
        )
        assert resp.status_code == 200

    @pytest.mark.asyncio
    @pytest.mark.parametrize("password", ["corta", "x" * 73, "Prueba\x00123"])
    async def test_invalid_password(self, async_client, password):
        assert (await register(async_client, "p@example.com", password=password)).status_code == 422


class TestLoginGuard:

    @pytest.mark.asyncio
    async def test_blocks_account_even_if_ip_changes(self, async_client):
        await register(async_client, "victima@example.com")
        await register(async_client, "otra@example.com")

        codes = [
            (await async_client.post(
                "/auth/login",
                json={"email": "victima@example.com", "password": "mala"},
                headers={"X-Forwarded-For": f"10.0.0.{i}"},
            )).status_code
            for i in range(11)
        ]
        assert codes == [401] * 10 + [429]

        blocked = await async_client.post(
            "/auth/login", json={"email": "Victima@example.com", "password": PASSWORD}
        )
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) > 0

        other = await async_client.post(
            "/auth/login", json={"email": "otra@example.com", "password": PASSWORD}
        )
        assert other.status_code == 200

    @pytest.mark.asyncio
    async def test_success_resets_counter(self, async_client):
        await register(async_client, "despistada@example.com")
        for _ in range(2):
            for _ in range(9):
                await async_client.post(
                    "/auth/login", json={"email": "despistada@example.com", "password": "mala"}
                )
            ok = await async_client.post(
                "/auth/login", json={"email": "despistada@example.com", "password": PASSWORD}
            )
            assert ok.status_code == 200


class TestPropertyData:

    @pytest.mark.asyncio
    @pytest.mark.parametrize("bad", [
        {"province_id": 9999},
        {"province_id": 0},
        {"province_id": 99999999999},
        {"amenity_ids": [99999]},
        {"price": 1e20},
        {"price": 0.001},
        {"area_m2": 1e12},
        {"title": "       "},
        {"title": "Casa\x00 linda"},
        {"description": "x" * 10_001},
    ])
    async def test_create_rejects(self, async_client, owner_headers, bad):  # noqa: F811
        resp = await async_client.post(
            "/properties", json={**PROPERTY_PAYLOAD, **bad}, headers=owner_headers
        )
        assert resp.status_code == 422, resp.text

    @pytest.mark.asyncio
    @pytest.mark.parametrize("field", [
        "title", "price", "currency", "province_id", "city", "status", "is_featured",
        "property_type", "operation_type",
    ])
    async def test_update_rejects_null(self, async_client, owner_headers, test_property, field):  # noqa: F811
        resp = await async_client.put(
            f"/properties/{test_property['id']}", json={field: None}, headers=owner_headers
        )
        assert resp.status_code == 422
        assert resp.json()["error"]["details"][0]["field"] == field

    @pytest.mark.asyncio
    async def test_optional_fields_can_be_cleared(self, async_client, owner_headers, test_property):  # noqa: F811
        resp = await async_client.put(
            f"/properties/{test_property['id']}",
            json={"bedrooms": None, "address": "", "description": None},
            headers=owner_headers,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert (body["bedrooms"], body["address"], body["description"]) == (None, None, None)

    @pytest.mark.asyncio
    async def test_sector_must_match_province(self, async_client, owner_headers):  # noqa: F811
        sector, province, other = await two_sectors(async_client)

        async def create(province_id):
            return await async_client.post("/properties", headers=owner_headers, json={
                **PROPERTY_PAYLOAD, "province_id": province_id, "sector_id": sector,
            })

        assert (await create(other)).status_code == 422
        created = await create(province)
        assert created.status_code == 201

        # Al cambiar solo la provincia, el sector anterior deja de aplicar
        url = f"/properties/{created.json()['id']}"
        moved = await async_client.put(url, json={"province_id": other}, headers=owner_headers)
        assert moved.status_code == 200
        assert moved.json()["sector"] is None
        assert (await async_client.put(
            url, json={"sector_id": sector}, headers=owner_headers
        )).status_code == 422

    @pytest.mark.asyncio
    async def test_repeated_amenities_are_merged(self, async_client, owner_headers):  # noqa: F811
        amenity = (await async_client.get("/catalogs/amenities")).json()[0]["items"][0]["id"]
        resp = await async_client.post("/properties", headers=owner_headers, json={
            **PROPERTY_PAYLOAD, "amenity_ids": [amenity, amenity],
        })
        assert resp.status_code == 201
        assert len(resp.json()["amenities"]) == 1

    @pytest.mark.asyncio
    async def test_owner_cannot_feature(self, async_client, owner_headers, test_property):  # noqa: F811
        url = f"/properties/{test_property['id']}"
        assert (await async_client.put(
            url, json={"is_featured": True}, headers=owner_headers
        )).status_code == 403
        # Reenviar el valor actual no es un cambio
        assert (await async_client.put(
            url, json={"is_featured": False}, headers=owner_headers
        )).status_code == 200

    @pytest.mark.asyncio
    async def test_admin_can_feature(self, async_client, db_session, test_property):  # noqa: F811
        from sqlalchemy import text
        token = (await register(async_client, "jefa@example.com")).json()["access_token"]
        await db_session.execute(text("UPDATE users SET role = 'admin' WHERE email = 'jefa@example.com'"))
        db_session.expire_all()
        resp = await async_client.put(
            f"/properties/{test_property['id']}", json={"is_featured": True},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        assert resp.json()["is_featured"] is True

    @pytest.mark.asyncio
    @pytest.mark.parametrize("query", [
        "province_id=99999999999", "page=99999999999999", "bedrooms_min=99999999999",
        "price_min=NaN", "amenity_slugs=%00",
    ])
    async def test_extreme_filters(self, async_client, query):
        assert (await async_client.get(f"/properties?{query}")).status_code == 422


class TestAmenityFilter:

    @pytest.mark.asyncio
    async def test_requires_all_requested_amenities(self, async_client, owner_headers):  # noqa: F811
        groups = (await async_client.get("/catalogs/amenities")).json()
        a, b = [i for g in groups for i in g["items"]][:2]

        async def create(ids):
            return (await async_client.post("/properties", headers=owner_headers, json={
                **PROPERTY_PAYLOAD, "status": "active", "amenity_ids": ids,
            })).json()["id"]

        both, only_a, none = await create([a["id"], b["id"]]), await create([a["id"]]), await create([])

        async def search(*slugs):
            resp = await async_client.get(
                "/properties", params={"amenity_slugs": list(slugs), "limit": 100}
            )
            assert resp.status_code == 200, resp.text
            return {i["id"] for i in resp.json()["items"]} & {both, only_a, none}

        assert await search() == {both, only_a, none}
        assert await search(a["slug"]) == {both, only_a}
        assert await search(a["slug"], b["slug"]) == {both}
        assert await search(a["slug"], a["slug"]) == {both, only_a}


class TestProfileData:

    @pytest.mark.asyncio
    @pytest.mark.parametrize("bad", [
        {"first_name": ""}, {"first_name": "   "}, {"last_name": "x" * 101},
        {"phone": "8" * 40}, {"phone": "555-1234"}, {"phone": "llámame 8095551234"},
        {"agency_name": "x" * 151}, {"license_number": "x" * 51},
    ])
    async def test_create_rejects(self, async_client, bad):
        token = (await register(async_client, "ag@example.com", "agent")).json()["access_token"]
        resp = await async_client.post(
            "/agents/me", json={"first_name": "Ana", "last_name": "Pérez", **bad},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 422, resp.text

    @pytest.mark.asyncio
    async def test_phone_can_be_cleared_but_not_name(self, async_client, owner_headers):  # noqa: F811
        async def put(**data):
            return await async_client.put("/owners/me", json=data, headers=owner_headers)

        assert (await put(phone="+1 (809) 555-1234")).json()["phone"] == "+1 (809) 555-1234"
        assert (await put(last_name="Díaz")).json()["phone"] == "+1 (809) 555-1234"
        assert (await put(phone="")).json()["phone"] is None
        assert (await put(first_name=None)).status_code == 422


class TestAlertData:

    @pytest.mark.asyncio
    async def test_rejects_bad_filters_and_nulls(self, async_client, auth_headers):
        bad = await async_client.post(
            "/alerts", json={"name": "x", "filters": {"price_min": -1}}, headers=auth_headers
        )
        assert bad.status_code == 422
        alert = (await async_client.post(
            "/alerts", json={"name": "Naco", "filters": {}}, headers=auth_headers
        )).json()
        for field in ("is_active", "filters"):
            resp = await async_client.put(
                f"/alerts/{alert['id']}", json={field: None}, headers=auth_headers
            )
            assert resp.status_code in (405, 422), resp.text


class TestDatabaseSafetyNet:

    @pytest.mark.asyncio
    async def test_db_rejection_is_not_500(self, async_client, owner_headers):  # noqa: F811
        """Si una validación faltara, la DB rechaza y el cliente recibe 409."""
        with patch("src.services.property_service.PropertyService._validate_catalogs"):
            resp = await async_client.post(
                "/properties", json={**PROPERTY_PAYLOAD, "province_id": 9999}, headers=owner_headers
            )
        assert resp.status_code == 409
        assert "9999" not in resp.text
