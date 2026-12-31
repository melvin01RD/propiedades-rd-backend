from types import SimpleNamespace
from unittest.mock import patch

import pytest
from starlette.requests import Request

from src.api.middleware.rate_limit import RateLimitMiddleware


def client_ip(secret: str, headers: dict[str, str]) -> str:
    request = Request({
        "type": "http",
        "client": ("172.16.0.9", 1234),
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
    })
    with patch("src.api.middleware.rate_limit.get_settings",
               return_value=SimpleNamespace(frontend_secret=secret)):
        return RateLimitMiddleware(app=None)._get_client_ip(request)


@pytest.mark.parametrize("secret, sent, expected", [
    ("clave", "clave", "200.1.2.3"),   # viene de nuestro frontend
    ("clave", "otra", "172.16.0.9"),
    ("clave", None, "172.16.0.9"),
    ("", "", "172.16.0.9"),            # sin configurar no se confía en nadie
])
def test_forwarded_ip_requires_secret(secret, sent, expected):
    headers = {"X-Forwarded-For": "200.1.2.3, 10.0.0.1"}
    if sent is not None:
        headers["X-Frontend-Secret"] = sent
    assert client_ip(secret, headers) == expected
