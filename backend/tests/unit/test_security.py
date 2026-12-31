from src.core.security import create_access_token, create_refresh_token, decode_token


def test_access_token_includes_role():
    payload = decode_token(create_access_token("user-1", role="agent"))
    assert payload["sub"] == "user-1"
    assert payload["type"] == "access"
    assert payload["role"] == "agent"


def test_access_token_without_role_omits_claim():
    assert "role" not in decode_token(create_access_token("user-1"))


def test_refresh_tokens_issued_in_same_second_are_different():
    """Si fueran iguales, la rotación revocaría también el token recién emitido."""
    assert create_refresh_token("user-1") != create_refresh_token("user-1")


def test_accepts_hashes_created_with_passlib():
    """Las cuentas creadas antes de quitar passlib deben poder entrar."""
    from src.core.security import verify_password

    old = "$2b$12$zu2rF1TtKn4f4KucNxBDM./MpdnD2rRWOyZh0vJY6OzhpiW4J3.qC"
    assert verify_password("Prueba123!", old)
    assert not verify_password("otra", old)


def test_password_hash_roundtrip_and_damaged_hash():
    from src.core.security import hash_password, verify_password

    assert verify_password("ñandú-segura", hash_password("ñandú-segura"))
    assert not verify_password("x" * 500, hash_password("otra"))
    assert not verify_password("x", "no-es-un-hash")


def test_token_without_expiry_is_rejected():
    import jwt
    import pytest
    from src.core.security import settings

    eternal = jwt.encode({"sub": "1", "type": "access"}, settings.secret_key, algorithm="HS256")
    with pytest.raises(jwt.PyJWTError):
        decode_token(eternal)
