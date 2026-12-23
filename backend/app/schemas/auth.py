from datetime import datetime

from typing import Annotated

from pydantic import AliasChoices, BaseModel, Field, field_validator

from app.schemas.common import ORMModel


def check_password_bytes(v: str | None) -> str | None:
    # bcrypt solo usa los primeros 72 bytes
    if v is not None and len(v.encode("utf-8")) > 72:
        raise ValueError("La contraseña no puede superar 72 bytes")
    return v


# Lista de precios del vendedor: fija (PRICE..PRICE5), "C" = según el nivel del cliente
PriceListCode = Annotated[str, Field(pattern=r"^(C|PRICE[1-5]?)$")]


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class UserOut(ORMModel):
    id: int
    username: str
    full_name: str
    is_active: bool
    is_admin: bool
    salesman_code: int | None = None
    warehouse: str | None = None
    price_list: str | None = None
    billing_user: str | None = Field(None, validation_alias=AliasChoices("sai_user", "billing_user"))
    own_customers_only: bool = False
    created_at: datetime


class TenantPublic(ORMModel):
    code: str
    name: str
    is_demo: bool


class TenantBranding(TenantPublic):
    """Lo que ve el login de la empresa (público): nombre de SAI (SYS), ciudad y logo. Sin NIT."""
    company_name: str | None = None
    city: str | None = None
    logo: str | None = None


class MeOut(UserOut):
    tenant: TenantPublic | None = None


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9._-]+$")
    full_name: str = Field("", max_length=150)
    password: str = Field(min_length=8)
    is_admin: bool = False
    salesman_code: int | None = None
    warehouse: str | None = Field(None, max_length=10)
    price_list: PriceListCode | None = None
    billing_user: str | None = Field(None, max_length=10, validation_alias=AliasChoices("billing_user", "sai_user"))
    own_customers_only: bool = False

    @field_validator("password")
    @classmethod
    def _password(cls, v: str) -> str:
        return check_password_bytes(v)


class UserUpdate(BaseModel):
    """Campos opcionales: solo se modifica lo que se envía."""
    full_name: str | None = Field(None, max_length=150)
    password: str | None = Field(None, min_length=8)
    is_active: bool | None = None
    is_admin: bool | None = None
    # Configuración de pedidos (se envían siempre juntos desde la pantalla de usuarios)
    salesman_code: int | None = None
    warehouse: str | None = Field(None, max_length=10)
    price_list: PriceListCode | None = None
    billing_user: str | None = Field(None, max_length=10, validation_alias=AliasChoices("billing_user", "sai_user"))
    own_customers_only: bool | None = None

    @field_validator("password")
    @classmethod
    def _password(cls, v: str | None) -> str | None:
        return check_password_bytes(v)


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)

    @field_validator("new_password")
    @classmethod
    def _password(cls, v: str) -> str:
        return check_password_bytes(v)
