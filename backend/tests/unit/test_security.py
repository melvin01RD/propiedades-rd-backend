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
