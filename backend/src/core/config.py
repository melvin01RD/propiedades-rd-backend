from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache

from src.core.leaked_keys import database_password, is_leaked


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        # Que un error de configuración no imprima las claves en los logs
        hide_input_in_errors=True,
        case_sensitive=False,
        # El .env puede tener variables de otras herramientas
        extra="ignore",
    )

    # App
    app_name: str = "propiedades-rd"
    environment: str = "development"
    # Apagado por defecto: expone /docs y escribe las consultas SQL en los logs
    debug: bool = False

    # Database
    database_url: str

    # Redis
    redis_url: str = "redis://localhost:6379"

    # Auth
    secret_key: str
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    # Compartida con Next.js; ver RateLimitMiddleware
    frontend_secret: str = ""

    # Cloudinary
    cloudinary_url: str = ""

    # Resend. Sin dominio propio solo se puede enviar desde onboarding@resend.dev
    # y únicamente al correo dueño de la cuenta.
    resend_api_key: str = ""
    email_from: str = "PropiedadesRD <onboarding@resend.dev>"
    # Base de los enlaces que van en los correos
    frontend_url: str = "http://localhost:3000"

    # CORS
    allowed_origins: list[str] = ["http://localhost:3000"]

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    @property
    def can_send_email(self) -> bool:
        # re_your_key_here era el valor de ejemplo del .env
        return self.resend_api_key not in ("", "re_your_key_here")

    @property
    def leaked_keys(self) -> list[str]:
        """Variables que todavía usan una clave publicada en GitHub."""
        found = []
        if is_leaked(self.secret_key):
            found.append("SECRET_KEY")
        if is_leaked(database_password(self.database_url)):
            found.append("DATABASE_URL")
        return found

    @field_validator("secret_key")
    @classmethod
    def secret_key_must_be_strong(cls, v: str) -> str:
        if len(v) < 32:
            raise ValueError(
                "SECRET_KEY debe tener al menos 32 caracteres. Genera una con: "
                'python -c "import secrets; print(secrets.token_hex(32))"'
            )
        return v

    @model_validator(mode="after")
    def production_must_be_safe(self) -> "Settings":
        if not self.is_production:
            return self
        problems = []
        if self.debug:
            problems.append("DEBUG debe ser false")
        if not self.frontend_secret:
            problems.append("falta FRONTEND_SECRET")
        if not self.frontend_url.startswith("https://"):
            problems.append("FRONTEND_URL debe ser la dirección https del sitio")
        if self.leaked_keys:
            problems.append(f"clave publicada en GitHub en: {', '.join(self.leaked_keys)}")
        if problems:
            raise ValueError("Configuración insegura para producción: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
