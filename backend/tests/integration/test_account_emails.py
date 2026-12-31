"""Confirmar el correo y recuperar la contraseña, de punta a punta."""

import re
import uuid

import pytest
import pytest_asyncio

from src.core.security import create_email_token

OLD, NEW = "Integration123!", "OtraClave456!"


def token_in(email) -> str:
    return re.search(r"token=([\w.-]+)", email.text).group(1)


@pytest_asyncio.fixture
async def account(async_client):
    address = f"correo_{uuid.uuid4().hex[:8]}@test.com"
    resp = await async_client.post("/auth/register", json={"email": address, "password": OLD, "role": "owner"})
    return address, {"Authorization": f"Bearer {resp.json()['access_token']}"}, resp.cookies["refresh_token"]


async def login(client, address, password):
    return (await client.post("/auth/login", json={"email": address, "password": password})).status_code


async def test_register_sends_the_link_and_it_confirms(async_client, outbox, account):
    address, headers, _ = account
    [email] = outbox
    assert email.to == address
    assert (await async_client.get("/auth/me", headers=headers)).json()["email_verified"] is False
    for _ in range(2):  # abrirlo dos veces no es un error
        assert (await async_client.post("/auth/verify-email", json={"token": token_in(email)})).status_code == 200
    assert (await async_client.get("/auth/me", headers=headers)).json()["email_verified"] is True

    # Ya confirmado: no se envía otro
    assert (await async_client.post("/auth/resend-verification", headers=headers)).status_code == 200
    assert len(outbox) == 1


async def test_resend_is_limited(async_client, outbox, account):
    _, headers, _ = account
    codes = [(await async_client.post("/auth/resend-verification", headers=headers)).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    assert len(outbox) == 4  # el del registro y tres más


async def test_reset_changes_password_and_closes_every_session(async_client, outbox, account):
    address, headers, refresh = account
    outbox.clear()
    assert (await async_client.post("/auth/forgot-password", json={"email": address.upper()})).status_code == 200
    token = token_in(outbox.pop())

    async def reset(password=NEW):
        return (await async_client.post("/auth/reset-password", json={"token": token, "password": password})).status_code

    assert await reset("corta") == 422
    assert await reset() == 200
    assert await reset() == 400  # sirve una sola vez
    assert "cambió" in outbox.pop().subject

    assert (await async_client.get("/auth/me", headers=headers)).status_code == 401
    async_client.cookies.clear()
    assert (await async_client.post("/auth/refresh", json={"refresh_token": refresh})).status_code == 401
    assert await login(async_client, address, OLD) == 401
    fresh = await async_client.post("/auth/login", json={"email": address, "password": NEW})
    me = await async_client.get("/auth/me", headers={"Authorization": f"Bearer {fresh.json()['access_token']}"})
    assert me.json()["email_verified"] is True
    assert (await async_client.post(
        "/auth/refresh", json={"refresh_token": fresh.cookies["refresh_token"]}
    )).status_code == 200


async def test_reset_unlocks_a_blocked_account(async_client, outbox, account):
    address, *_ = account
    for _ in range(10):
        await login(async_client, address, "mala")
    assert await login(async_client, address, OLD) == 429
    await async_client.post("/auth/forgot-password", json={"email": address})
    await async_client.post("/auth/reset-password", json={"token": token_in(outbox[-1]), "password": NEW})
    assert await login(async_client, address, NEW) == 200


async def test_forgot_does_not_reveal_accounts(async_client, outbox, account):
    address, *_ = account
    outbox.clear()
    known = await async_client.post("/auth/forgot-password", json={"email": address})
    unknown = await async_client.post("/auth/forgot-password", json={"email": "nadie@test.com"})
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    assert len(outbox) == 1
    for _ in range(5):
        assert (await async_client.post("/auth/forgot-password", json={"email": address})).status_code == 200
    assert len(outbox) == 3


async def test_tokens_only_work_for_their_purpose(async_client, outbox, account):
    _, headers, refresh = account
    me = (await async_client.get("/auth/me", headers=headers)).json()
    verify = token_in(outbox[0])
    session = headers["Authorization"].split()[1]
    leave = create_email_token(uuid.UUID(me["id"]), "unsubscribe")
    for wrong in (verify, session, refresh, leave, "x", ""):
        resp = await async_client.post("/auth/reset-password", json={"token": wrong, "password": NEW})
        assert resp.status_code == 400
        assert (await async_client.post("/alerts/unsubscribe", json={"token": wrong})).status_code == (204 if wrong == leave else 400)
    for wrong in (session, refresh, leave):
        assert (await async_client.post("/auth/verify-email", json={"token": wrong})).status_code == 400
    # Y ninguno de los correos abre una sesión
    for link in (verify, leave):
        assert (await async_client.get("/auth/me", headers={"Authorization": f"Bearer {link}"})).status_code == 401


@pytest.mark.parametrize("path", ["/auth/forgot-password", "/auth/reset-password", "/auth/verify-email"])
async def test_bad_bodies_are_422(async_client, path):
    assert (await async_client.post(path, json={})).status_code == 422
