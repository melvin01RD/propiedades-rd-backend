import pytest

from tests.integration.test_property_endpoints import PROPERTY_PAYLOAD, owner_headers  # noqa: F401


@pytest.fixture
def listing(async_client, owner_headers):  # noqa: F811
    """Publica propiedades y busca solo entre ellas, sin depender de lo que ya haya en la DB."""
    names: dict[str, str] = {}

    async def publish(name, **data):
        resp = await async_client.post("/properties", headers=owner_headers, json={
            **PROPERTY_PAYLOAD, "status": "active", "description": None, "address": None, **data,
        })
        assert resp.status_code == 201, resp.text
        names[resp.json()["id"]] = name

    async def search(**params):
        resp = await async_client.get("/properties", params={"limit": 100, **params})
        assert resp.status_code == 200, resp.text
        return [names[i["id"]] for i in resp.json()["items"] if i["id"] in names]

    return publish, search


@pytest.mark.asyncio
async def test_text_search(async_client, listing):
    publish, search = listing
    pool = next(
        a["id"] for g in (await async_client.get("/catalogs/amenities")).json()
        for a in g["items"] if a["slug"] == "piscina"
    )
    await publish("samana", title="Vista al mar", property_type="house", operation_type="sale", city="Samaná")
    await publish("naco", title="Moderno en Naco", property_type="apartment", operation_type="rent",
                  city="Santo Domingo", amenity_ids=[pool])
    await publish("local", title="Esquina céntrica", property_type="commercial", operation_type="rent",
                  city="Santiago", description="Antes era una casa")

    assert await search(q="samana") == ["samana"]
    assert await search(q="SAMANÁ") == ["samana"]
    assert await search(q="casas en venta samaná") == ["samana"]
    assert await search(q="apartamentos en alquiler") == ["naco"]
    assert await search(q="apartamento naco piscina") == ["naco"]
    assert await search(q="locales comerciales") == ["local"]
    assert "local" not in await search(q="casa")
    assert await search(q="naco samana") == []
    assert await search(q="%%%") == []
    assert set(await search(q="  ")) == {"samana", "naco", "local"}


@pytest.mark.asyncio
async def test_matches_province_and_sector(async_client, listing):
    publish, search = listing
    provinces = (await async_client.get("/catalogs/provinces")).json()
    for province in provinces:
        sectors = (await async_client.get(f"/catalogs/provinces/{province['id']}/sectors")).json()
        if sectors:
            break
    await publish("x", title="Oportunidad unica", city="Ciudad", province_id=province["id"], sector_id=sectors[0]["id"])

    assert "x" in await search(q=province["name"])
    assert "x" in await search(q=sectors[0]["name"])


@pytest.mark.asyncio
async def test_currency_and_price_order(listing):
    publish, search = listing
    await publish("usd200", price=200, currency="USD")
    await publish("dop150", price=150, currency="DOP")
    await publish("usd100", price=100, currency="USD")

    assert await search(order_by="price_asc") == ["usd100", "usd200", "dop150"]
    assert await search(order_by="price_desc") == ["usd200", "usd100", "dop150"]
    assert await search(currency="DOP", price_max=1000) == ["dop150"]


@pytest.mark.asyncio
async def test_area_order_leaves_unknown_last(listing):
    publish, search = listing
    await publish("sin", area_m2=None)
    await publish("chica", area_m2=50)
    await publish("grande", area_m2=500)
    assert await search(order_by="area_desc") == ["grande", "chica", "sin"]
