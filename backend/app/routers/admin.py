"""Panel del superadministrador (multiempresa).

  GET  /admin                                   -> formulario
  POST /api/admin/login                         -> token de superadministrador
  GET  /api/admin/tenants                       -> empresas
  POST /api/admin/tenants                       -> crear empresa (esquema, tablas, primer administrador y clave)
  PATCH /api/admin/tenants/{id}                 -> nombre, código, activa, demo
  POST /api/admin/tenants/{id}/migrator-key     -> generar clave nueva del migrador (se muestra una sola vez)
  GET/POST/PATCH /api/admin/tenants/{id}/users  -> usuarios de la empresa
  GET  /api/admin/log                           -> bitácora

  GET  /api/tenants/{code}                      -> nombre de la empresa para el login (público)
"""
import os
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import AppSettingLog, PlatformAdmin, Tenant, public_session, session_for
from app.models import User
from app.schemas.auth import TenantBranding, TenantPublic, Token, UserOut, check_password_bytes
from app.security import (
    authenticate,
    check_login_allowed,
    create_platform_token,
    get_platform_admin,
    get_platform_db,
    hash_password,
    register_login_failure,
    register_login_success,
)
from app.tenancy import check_code, create_tenant, normalize_code, set_migrator_key, tenant_by_code, tenant_user_counts

router = APIRouter(prefix="/admin", tags=["admin (superadministrador)"])
public = APIRouter(prefix="/tenants", tags=["empresas"])
page = APIRouter(include_in_schema=False)

ADMIN_HTML = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "admin.html")
NO_STORE = {"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache"}
USERNAME_PATTERN = r"^[A-Za-z0-9._-]+$"


class TenantOut(BaseModel):
    id: int
    code: str
    name: str
    schema_name: str
    is_active: bool
    is_demo: bool
    migrator_key_set: bool
    migrator_key_set_at: datetime | None
    last_sync_at: datetime | None
    created_at: datetime
    users: int = 0
    admins: int = 0


class TenantCreate(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=2, max_length=150)
    is_demo: bool = False
    admin_username: str = Field(min_length=3, max_length=50, pattern=USERNAME_PATTERN)
    admin_password: str = Field(min_length=8)

    @field_validator("admin_password")
    @classmethod
    def _password(cls, v: str) -> str:
        return check_password_bytes(v)


class TenantUpdate(BaseModel):
    code: str | None = Field(None, min_length=1, max_length=40)
    name: str | None = Field(None, min_length=2, max_length=150)
    is_active: bool | None = None
    is_demo: bool | None = None


class TenantUserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=50, pattern=USERNAME_PATTERN)
    full_name: str = Field("", max_length=150)
    password: str = Field(min_length=8)
    is_admin: bool = False

    @field_validator("password")
    @classmethod
    def _password(cls, v: str) -> str:
        return check_password_bytes(v)


class TenantUserUpdate(BaseModel):
    full_name: str | None = Field(None, max_length=150)
    password: str | None = Field(None, min_length=8)
    is_active: bool | None = None
    is_admin: bool | None = None

    @field_validator("password")
    @classmethod
    def _password(cls, v: str | None) -> str | None:
        return check_password_bytes(v)


def _out(t: Tenant) -> TenantOut:
    try:
        counts = tenant_user_counts(t.schema_name)
    except Exception:
        counts = {}  # el esquema no existe o no tiene tablas
    return TenantOut(
        id=t.id, code=t.code, name=t.name, schema_name=t.schema_name, is_active=t.is_active, is_demo=t.is_demo,
        migrator_key_set=bool(t.migrator_key_hash), migrator_key_set_at=t.migrator_key_set_at,
        last_sync_at=t.last_sync_at, created_at=t.created_at, **counts,
    )


def _log(db: Session, key: str, new: str, admin: PlatformAdmin) -> None:
    db.add(AppSettingLog(key=key, old_value=None, new_value=new[:200], changed_by=admin.username))


def _tenant_or_404(db: Session, tenant_id: int) -> Tenant:
    t = db.get(Tenant, tenant_id)
    if t is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Empresa no encontrada")
    return t


# ── Sesión del superadministrador ─────────────────────────────────────────────

@router.post("/login", response_model=Token)
def platform_login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_platform_db)):
    username = form.username.strip()
    lock_key = f"platform:{username}"
    check_login_allowed(lock_key)
    admin = authenticate(db, username, form.password, model=PlatformAdmin)
    if admin is None:
        register_login_failure(lock_key)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Usuario o contraseña incorrectos")
    register_login_success(lock_key)
    token, expires_in = create_platform_token(admin)
    return Token(access_token=token, expires_in=expires_in)


@router.get("/me")
def platform_me(admin: PlatformAdmin = Depends(get_platform_admin)):
    return {"username": admin.username, "frontend_url": settings.FRONTEND_URL.rstrip("/")}


# ── Empresas ──────────────────────────────────────────────────────────────────

@router.get("/tenants", response_model=list[TenantOut])
def list_tenants(db: Session = Depends(get_platform_db), admin: PlatformAdmin = Depends(get_platform_admin)):
    return [_out(t) for t in db.scalars(select(Tenant).order_by(Tenant.name))]


@router.post("/tenants", status_code=status.HTTP_201_CREATED)
def new_tenant(data: TenantCreate, db: Session = Depends(get_platform_db),
               admin: PlatformAdmin = Depends(get_platform_admin)):
    try:
        tenant = create_tenant(db, data.code, data.name, is_demo=data.is_demo)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    with session_for(tenant.schema_name) as tdb:
        tdb.add(User(username=data.admin_username, full_name="", hashed_password=hash_password(data.admin_password),
                     is_admin=True, is_active=True))
        tdb.commit()
    key = set_migrator_key(tenant)
    _log(db, "tenant.create", f"{tenant.code} ({tenant.schema_name})", admin)
    db.commit()
    return JSONResponse({"tenant": _out(tenant).model_dump(mode="json"), "migrator_key": key},
                        status_code=status.HTTP_201_CREATED, headers=NO_STORE)


@router.patch("/tenants/{tenant_id}", response_model=TenantOut)
def update_tenant(tenant_id: int, data: TenantUpdate, db: Session = Depends(get_platform_db),
                  admin: PlatformAdmin = Depends(get_platform_admin)):
    t = _tenant_or_404(db, tenant_id)
    cambios = []
    if data.code is not None and normalize_code(data.code) != t.code:
        try:
            code = check_code(data.code)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        if tenant_by_code(db, code):
            raise HTTPException(status_code=409, detail=f"Ya existe una empresa con el código {code}")
        cambios.append(f"código {t.code} → {code}")
        t.code = code
    if data.name is not None and data.name.strip() != t.name:
        cambios.append(f"nombre → {data.name.strip()}")
        t.name = data.name.strip()
    if data.is_active is not None and data.is_active != t.is_active:
        cambios.append("activada" if data.is_active else "desactivada")
        t.is_active = data.is_active
    if data.is_demo is not None and data.is_demo != t.is_demo:
        cambios.append("demo" if data.is_demo else "cliente")
        t.is_demo = data.is_demo
    if cambios:
        _log(db, "tenant.update", f"{t.code}: {', '.join(cambios)}", admin)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=409, detail="El código ya está en uso")
    return _out(t)


@router.post("/tenants/{tenant_id}/migrator-key")
def rotate_migrator_key(tenant_id: int, db: Session = Depends(get_platform_db),
                        admin: PlatformAdmin = Depends(get_platform_admin)):
    """Genera una clave nueva; la anterior deja de funcionar de inmediato. Solo se muestra esta vez."""
    t = _tenant_or_404(db, tenant_id)
    key = set_migrator_key(t)
    _log(db, "tenant.migrator_key", f"{t.code}: clave nueva", admin)
    db.commit()
    return JSONResponse({"migrator_key": key, "tenant": t.code}, headers=NO_STORE)


# ── Usuarios de una empresa ───────────────────────────────────────────────────

@router.get("/tenants/{tenant_id}/users", response_model=list[UserOut])
def tenant_users(tenant_id: int, db: Session = Depends(get_platform_db),
                 admin: PlatformAdmin = Depends(get_platform_admin)):
    t = _tenant_or_404(db, tenant_id)
    with session_for(t.schema_name) as tdb:
        return tdb.scalars(select(User).order_by(User.username)).all()


@router.post("/tenants/{tenant_id}/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def tenant_user_create(tenant_id: int, data: TenantUserCreate, db: Session = Depends(get_platform_db),
                       admin: PlatformAdmin = Depends(get_platform_admin)):
    t = _tenant_or_404(db, tenant_id)
    with session_for(t.schema_name) as tdb:
        if tdb.scalar(select(User.id).where(func.lower(User.username) == data.username.lower())):
            raise HTTPException(status_code=409, detail="El nombre de usuario ya existe en esta empresa")
        user = User(username=data.username, full_name=data.full_name.strip(),
                    hashed_password=hash_password(data.password), is_admin=data.is_admin, is_active=True)
        tdb.add(user)
        tdb.commit()
    _log(db, "tenant.user", f"{t.code}: crea {data.username}{' (admin)' if data.is_admin else ''}", admin)
    db.commit()
    return user


@router.patch("/tenants/{tenant_id}/users/{user_id}", response_model=UserOut)
def tenant_user_update(tenant_id: int, user_id: int, data: TenantUserUpdate, db: Session = Depends(get_platform_db),
                       admin: PlatformAdmin = Depends(get_platform_admin)):
    t = _tenant_or_404(db, tenant_id)
    with session_for(t.schema_name) as tdb:
        user = tdb.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="Usuario no encontrado")
        cambios = []
        if data.full_name is not None:
            user.full_name = data.full_name.strip()
        if data.password is not None:
            user.hashed_password = hash_password(data.password)
            cambios.append("clave")
        if data.is_active is not None:
            user.is_active = data.is_active
            cambios.append("activo" if data.is_active else "inactivo")
        if data.is_admin is not None:
            user.is_admin = data.is_admin
            cambios.append("admin" if data.is_admin else "no admin")
        tdb.commit()
    _log(db, "tenant.user", f"{t.code}: {user.username} {', '.join(cambios) or 'datos'}", admin)
    db.commit()
    return user


@router.get("/log")
def admin_log(db: Session = Depends(get_platform_db), admin: PlatformAdmin = Depends(get_platform_admin)):
    rows = db.scalars(select(AppSettingLog).order_by(AppSettingLog.id.desc()).limit(30)).all()
    return [{"key": r.key, "value": r.new_value, "by": r.changed_by, "at": r.changed_at} for r in rows]


# ── Público: nombre de la empresa para el login del frontend ─────────────────

@public.get("/{code}", response_model=TenantBranding)
def tenant_info(code: str):
    with public_session() as db:
        t = tenant_by_code(db, code)
    if t is None or not t.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Empresa no encontrada")
    out = TenantBranding(code=t.code, name=t.name, is_demo=t.is_demo)
    # Marca de la empresa para el login: datos de SAI (los trae el migrador) y el logo del administrador.
    # Solo nombre, ciudad y logo (sin NIT): este endpoint no pide sesión.
    try:
        from app.models.setting import Setting
        db = session_for(t.schema_name)
        try:
            company = (db.get(Setting, "company") or Setting(value={})).value or {}
            logo = db.get(Setting, "logo")
        finally:
            db.close()
        out.company_name = company.get("name")
        out.city = company.get("city")
        out.logo = logo.value if logo else None
    except Exception:
        pass  # sin marca: el login se ve con lo genérico
    return out


@page.get("/admin", response_class=HTMLResponse)
def admin_page():
    with open(ADMIN_HTML, encoding="utf-8") as f:
        return HTMLResponse(f.read(), headers={"Cache-Control": "no-store"})
