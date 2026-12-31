import httpx
import pytest

from src.core import email as email_module
from src.core.config import Settings
from src.core.email import Email, EmailError, EmailQuotaExceeded

# El original: la fixture outbox reemplaza el del módulo en cada test
deliver = email_module.deliver

REPEAT = "una-vez"
EMAIL = Email(to="ana@example.com", subject="Hola", html="<p>Hola</p>", text="enlace-secreto", idempotency_key=REPEAT)
KEY = "re_prueba"


@pytest.fixture
def resend(monkeypatch):
    """Simula Resend con una lista de respuestas y guarda las peticiones."""
    requests, answers = [], []

    def handler(request):
        requests.append(request)
        return answers.pop(0)

    async def no_wait(_):
        pass

    real = httpx.AsyncClient
    monkeypatch.setattr(email_module.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(email_module.asyncio, "sleep", no_wait)
    return requests, answers


def configure(monkeypatch, **values):
    base = {
        "database_url": "postgresql+asyncpg://u:p@localhost/db", "secret_key": "s" * 32,
        "frontend_secret": "f" * 32, "frontend_url": "https://sitio.example", "resend_api_key": KEY,
    }
    settings = Settings(_env_file=None, **{**base, **values})
    monkeypatch.setattr(email_module, "get_settings", lambda: settings)


async def test_sends_what_resend_expects(monkeypatch, resend):
    configure(monkeypatch, email_from="PropiedadesRD <hola@sitio.example>")
    requests, answers = resend
    answers.append(httpx.Response(200, json={"id": "1"}))
    await deliver(EMAIL)
    [request] = requests
    assert str(request.url) == "https://api.resend.com/emails"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert request.headers["idempotency-key"] == REPEAT
    body = request.read().decode()
    assert '"to":["ana@example.com"]' in body and "hola@sitio.example" in body


@pytest.mark.parametrize("answers, error, calls", [
    ([(429, "rate_limit_exceeded"), (200, "")], None, 2),
    ([(429, "rate_limit_exceeded")] * 2, EmailError, 2),
    ([(429, "daily_quota_exceeded")], EmailQuotaExceeded, 1),
    ([(403, "validation_error")], EmailError, 1),
])
async def test_errors(monkeypatch, resend, answers, error, calls):
    configure(monkeypatch)
    requests, queue = resend
    queue.extend(httpx.Response(status, json={"name": name, "message": "x"}) for status, name in answers)
    if error:
        with pytest.raises(error) as caught:
            await deliver(EMAIL)
        assert KEY not in str(caught.value)
    else:
        await deliver(EMAIL)
    assert len(requests) == calls


@pytest.mark.parametrize("key", ["", "re_your_key_here"])
async def test_without_key_it_is_shown_in_the_terminal(monkeypatch, resend, caplog, key):
    configure(monkeypatch, resend_api_key=key)
    with caplog.at_level("INFO"):
        await deliver(EMAIL)
    assert resend[0] == [] and "enlace-secreto" in caplog.text


async def test_in_production_links_never_reach_the_logs(monkeypatch, resend, caplog):
    configure(monkeypatch, resend_api_key="", environment="production")
    with caplog.at_level("INFO"), pytest.raises(EmailError):
        await deliver(EMAIL)
    assert "enlace-secreto" not in caplog.text
