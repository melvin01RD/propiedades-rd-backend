import uuid
from unittest.mock import AsyncMock, patch

import pytest

from src.core.cloudinary import Cloudinary
from src.core.config import get_settings
from tests.integration.test_property_endpoints import (  # noqa: F401 — fixtures
    other_owner_headers, owner_headers, test_property,
)

CLIENT = Cloudinary("demo", "123", "secreto")


@pytest.fixture(autouse=True)
def cloudinary(monkeypatch):
    monkeypatch.setattr(get_settings(), "cloudinary_url", "cloudinary://123:secreto@demo")
    with patch.object(Cloudinary, "destroy", AsyncMock()) as destroy:
        yield destroy


def uploaded(public_id: str, version: int = 1700000000) -> dict:
    """Lo que Cloudinary respondería tras subir la foto."""
    return {
        "public_id": public_id, "version": version,
        "signature": CLIENT.sign({"public_id": public_id, "version": version}),
    }


@pytest.fixture
def photos(async_client, owner_headers, test_property):  # noqa: F811
    url = f"/properties/{test_property['id']}"

    async def add() -> dict:
        ticket = (await async_client.post(f"{url}/images/ticket", headers=owner_headers)).json()
        resp = await async_client.post(
            f"{url}/images", json=uploaded(ticket["fields"]["public_id"]), headers=owner_headers
        )
        assert resp.status_code == 201, resp.text
        return resp.json()

    async def current() -> list[dict]:
        return (await async_client.get(url, headers=owner_headers)).json()["images"]

    return url, add, current


@pytest.mark.asyncio
async def test_upload_flow(async_client, owner_headers, photos):  # noqa: F811
    url, add, current = photos
    first, second = await add(), await add()

    assert first["cloudinary_url"].startswith("https://res.cloudinary.com/demo/image/upload/v1700000000/")
    assert [(i["id"], i["is_cover"]) for i in await current()] == [(first["id"], True), (second["id"], False)]

    await async_client.put(url, json={"status": "active"}, headers=owner_headers)
    listed = (await async_client.get("/properties?limit=100")).json()["items"]
    assert next(p for p in listed if url.endswith(p["id"]))["cover_image"] == first["cloudinary_url"]


@pytest.mark.asyncio
async def test_retry_does_not_duplicate(async_client, owner_headers, photos):  # noqa: F811
    url, _, current = photos
    ticket = (await async_client.post(f"{url}/images/ticket", headers=owner_headers)).json()
    body = uploaded(ticket["fields"]["public_id"])
    ids = {(await async_client.post(f"{url}/images", json=body, headers=owner_headers)).json()["id"] for _ in range(2)}
    assert len(ids) == 1 and len(await current()) == 1


@pytest.mark.asyncio
async def test_rejects_forged_or_foreign_photo(async_client, owner_headers, photos):  # noqa: F811
    url, _, current = photos
    mine = f"propiedades-rd/{url.split('/')[-1]}/x"
    for body in (
        {**uploaded(mine), "signature": "0" * 40},
        {**uploaded(mine), "version": 5},
        uploaded(f"propiedades-rd/{uuid.uuid4()}/x"),
        uploaded("otra-carpeta/x"),
        {**uploaded(mine), "public_id": "https://malo.com/x.jpg"},
    ):
        resp = await async_client.post(f"{url}/images", json=body, headers=owner_headers)
        assert resp.status_code == 422
    assert await current() == []


@pytest.mark.asyncio
async def test_reorder_changes_cover(async_client, owner_headers, photos):  # noqa: F811
    url, add, current = photos
    a, b, c = [(await add())["id"] for _ in range(3)]
    resp = await async_client.put(f"{url}/images", json={"image_ids": [c, a, b]}, headers=owner_headers)
    assert resp.status_code == 200
    images = await current()
    assert [i["id"] for i in images] == [c, a, b]
    assert [i["is_cover"] for i in images] == [True, False, False]

    for wrong in ([a, b], [a, a, b], [a, b, str(uuid.uuid4())]):
        resp = await async_client.put(f"{url}/images", json={"image_ids": wrong}, headers=owner_headers)
        assert resp.status_code == 409


@pytest.mark.asyncio
async def test_delete_moves_cover_and_removes_file(async_client, owner_headers, photos, cloudinary):  # noqa: F811
    url, add, current = photos
    a, b = await add(), await add()
    assert (await async_client.delete(f"{url}/images/{a['id']}", headers=owner_headers)).status_code == 204
    assert [(i["id"], i["is_cover"], i["sort_order"]) for i in await current()] == [(b["id"], True, 0)]
    cloudinary.assert_awaited_once()
    assert (await async_client.delete(f"{url}/images/{a['id']}", headers=owner_headers)).status_code == 404


@pytest.mark.asyncio
async def test_limit(async_client, owner_headers, photos):  # noqa: F811
    url, add, _ = photos
    with patch("src.services.image_service.MAX_IMAGES", 2):
        await add(), await add()
        assert (await async_client.post(f"{url}/images/ticket", headers=owner_headers)).status_code == 409


@pytest.mark.asyncio
async def test_only_owner(async_client, photos, other_owner_headers):  # noqa: F811
    url, add, _ = photos
    photo = await add()
    calls = [
        ("POST", f"{url}/images/ticket", None), ("POST", f"{url}/images", uploaded("x")),
        ("PUT", f"{url}/images", {"image_ids": [photo["id"]]}), ("DELETE", f"{url}/images/{photo['id']}", None),
    ]
    for method, path, body in calls:
        assert (await async_client.request(method, path, json=body, headers=other_owner_headers)).status_code == 403
        assert (await async_client.request(method, path, json=body)).status_code == 401


@pytest.mark.asyncio
async def test_not_configured(async_client, owner_headers, photos, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "cloudinary_url", "")
    resp = await async_client.post(f"{photos[0]}/images/ticket", headers=owner_headers)
    assert resp.status_code == 503
