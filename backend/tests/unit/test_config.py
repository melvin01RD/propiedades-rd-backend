import hashlib
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from src.core.config import Settings
from src.core.leaked_keys import database_password

GOOD = {
    "database_url": "postgresql+asyncpg://user:pass@localhost/db",
    "secret_key": "s" * 32,
    "environment": "production",
    "debug": False,
    "frontend_secret": "f" * 32,
    "frontend_url": "https://propiedades.example",
}


def build(**values) -> Settings:
    return Settings(_env_file=None, **{**GOOD, **values})


def test_valid_production_settings():
    assert build().is_production


@pytest.mark.parametrize("bad, message", [
    ({"debug": True}, "DEBUG"),
    ({"frontend_secret": ""}, "FRONTEND_SECRET"),
    ({"frontend_url": "http://localhost:3000"}, "FRONTEND_URL"),
    ({"secret_key": "corta"}, "SECRET_KEY"),
    ({"secret_key": ""}, "SECRET_KEY"),
])
def test_unsafe_production_is_rejected(bad, message):
    with pytest.raises(ValidationError, match=message) as error:
        build(**bad)
    assert "corta" not in str(error.value)
    assert "pass@localhost" not in str(error.value)


def test_debug_is_off_by_default(monkeypatch):
    monkeypatch.delenv("DEBUG", raising=False)
    values = {k: v for k, v in GOOD.items() if k != "debug"}
    assert Settings(_env_file=None, **values).debug is False


def test_leaked_keys_are_detected():
    leaked = {hashlib.sha256(v.encode()).hexdigest() for v in ("filtrada" * 4, "clavedb")}
    with patch("src.core.leaked_keys._LEAKED", leaked):
        dev = build(
            environment="development", secret_key="filtrada" * 4,
            database_url="postgresql+asyncpg://user:clavedb@host/db",
        )
        assert dev.leaked_keys == ["SECRET_KEY", "DATABASE_URL"]
        with pytest.raises(ValidationError, match="publicada en GitHub"):
            build(secret_key="filtrada" * 4)
    assert build().leaked_keys == []


@pytest.mark.parametrize("url, password", [
    ("postgresql+asyncpg://u:p%40ss@h/db?ssl=require", "p%40ss"),
    ("postgresql://localhost/db", ""),
    ("", ""),
])
def test_database_password(url, password):
    assert database_password(url) == password
