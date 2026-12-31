from typing import Annotated

from pydantic import AfterValidator, BaseModel, EmailStr, Field, field_validator
from src.core.security import BCRYPT_MAX_BYTES
from src.persistence.models.user import UserRole


# Ana@x.com y ana@x.com son la misma cuenta
NormalizedEmail = Annotated[EmailStr, AfterValidator(str.lower)]


def _validate_new_password(v: str) -> str:
    if len(v) < 8:
        raise ValueError("La contraseña debe tener al menos 8 caracteres")
    if len(v.encode()) > BCRYPT_MAX_BYTES:
        raise ValueError("La contraseña es demasiado larga")
    if "\x00" in v:
        raise ValueError("La contraseña contiene caracteres no permitidos")
    return v


NewPassword = Annotated[str, AfterValidator(_validate_new_password)]


class RegisterRequest(BaseModel):
    email: NormalizedEmail
    password: NewPassword
    role: UserRole

    @field_validator("role")
    @classmethod
    def role_must_not_be_admin(cls, v: UserRole) -> UserRole:
        if v == UserRole.admin:
            raise ValueError("No puedes registrarte como administrador")
        return v


class LoginRequest(BaseModel):
    email: NormalizedEmail
    password: str = Field(max_length=1024, pattern=r"^[^\x00]*$")


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class ForgotPasswordRequest(BaseModel):
    email: NormalizedEmail


class EmailTokenRequest(BaseModel):
    token: str = Field(max_length=2000)


class ResetPasswordRequest(EmailTokenRequest):
    password: NewPassword


class UserResponse(BaseModel):
    id: str
    email: str
    role: UserRole
    is_active: bool
    email_verified: bool

    model_config = {"from_attributes": True}
