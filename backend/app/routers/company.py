"""Datos de la empresa: los de SAI (tabla SYS, los trae el migrador) y el logo que sube el administrador.

Se guardan en la tabla settings del esquema de la empresa: clave "company" (dict de SAI) y "logo"
(imagen como data URL). Todos los usuarios los ven; solo el administrador cambia el logo.
"""
import base64
import re

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.models import User
from app.models.setting import Setting
from app.security import get_current_admin, get_current_user, get_db

router = APIRouter(prefix="/company", tags=["company"])

COMPANY_FIELDS = ("name", "nit", "address", "city", "phone", "email")
MAX_LOGO_BYTES = 300 * 1024
LOGO_RE = re.compile(r"^data:image/(png|jpeg|webp|gif);base64,([A-Za-z0-9+/=]+)$")


class CompanyOut(BaseModel):
    name: str | None = None
    nit: str | None = None
    address: str | None = None
    city: str | None = None
    phone: str | None = None
    email: str | None = None
    logo: str | None = None   # data URL


class LogoIn(BaseModel):
    logo: str | None = Field(None, max_length=MAX_LOGO_BYTES * 2)  # None = quitar el logo


def get_value(db: Session, key: str):
    row = db.get(Setting, key)
    return row.value if row else None


def set_value(db: Session, key: str, value, username: str) -> None:
    row = db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=value, updated_by=username))
    else:
        row.value, row.updated_by = value, username


def company_out(db: Session) -> CompanyOut:
    data = get_value(db, "company") or {}
    return CompanyOut(**{k: data.get(k) for k in COMPANY_FIELDS}, logo=get_value(db, "logo"))


@router.get("", response_model=CompanyOut)
def get_company(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return company_out(db)


@router.put("/logo", response_model=CompanyOut)
def set_logo(data: LogoIn, db: Session = Depends(get_db), admin: User = Depends(get_current_admin)):
    logo = (data.logo or "").strip() or None
    if logo:
        m = LOGO_RE.match(logo)
        if not m:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "El logo debe ser una imagen PNG, JPG, WEBP o GIF")
        try:
            size = len(base64.b64decode(m.group(2), validate=True))
        except ValueError:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "La imagen del logo no es válida")
        if size > MAX_LOGO_BYTES:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "El logo no puede pesar más de 300 KB")
    set_value(db, "logo", logo, admin.username)
    db.commit()
    return company_out(db)
