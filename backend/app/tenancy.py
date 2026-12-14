"""Empresas: búsqueda por código o por clave del migrador, y creación de empresas nuevas."""
import hashlib
import re
import secrets
import unicodedata
from datetime import datetime, timezone

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.database import Tenant, check_schema, engine, init_db, session_for

CODE_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$")
# Rutas del frontend que no pueden ser código de empresa
RESERVED_CODES = {"api", "admin", "assets", "login", "docs", "static", "invoices", "orders", "settings", "health"}


def normalize_code(code: str) -> str:
    return (code or "").strip().lower()


def check_code(code: str) -> str:
    code = normalize_code(code)
    if not CODE_RE.match(code) or code in RESERVED_CODES:
        raise ValueError("Código inválido: use minúsculas, números y guiones (ej. empresa-1), máximo 40 caracteres")
    return code


def schema_for_name(name: str) -> str:
    """Esquema a partir del nombre de la empresa: "Fragancias Del Valle" -> fragancias_del_valle.
    Minúsculas, sin tildes, y espacios o símbolos como _."""
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    if s and s[0].isdigit():
        s = "e_" + s  # un esquema no puede empezar por número
    s = s[:63].rstrip("_")
    try:
        return check_schema(s)
    except ValueError:
        raise ValueError(f"El nombre «{name}» no sirve como esquema ({s or 'vacío'}); use otro nombre")


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def new_migrator_key() -> str:
    return "mig_" + secrets.token_urlsafe(32)


def set_migrator_key(tenant: Tenant, key: str | None = None) -> str:
    """Asigna una clave nueva (o la indicada) y devuelve el texto plano, que no se guarda."""
    key = key or new_migrator_key()
    tenant.migrator_key_hash = hash_key(key)
    tenant.migrator_key_set_at = datetime.now(timezone.utc)
    return key


def tenant_by_code(db: Session, code: str) -> Tenant | None:
    return db.scalar(select(Tenant).where(Tenant.code == normalize_code(code)))


def tenant_by_key(db: Session, key: str) -> Tenant | None:
    return db.scalar(select(Tenant).where(Tenant.migrator_key_hash == hash_key(key)))


def schema_in_use(schema: str) -> bool:
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT 1 FROM information_schema.schemata WHERE schema_name = :s"), {"s": schema}
        ).first() is not None


def create_tenant(db: Session, code: str, name: str, schema: str | None = None, is_demo: bool = False) -> Tenant:
    """Registra la empresa y crea su esquema (por defecto con el nombre de la empresa) y sus tablas.
    Un esquema indicado explícitamente que ya existe se reutiliza (empresas que ya tenían datos)."""
    code = check_code(code)
    explicit = bool(schema)
    schema = check_schema(schema) if schema else schema_for_name(name)
    if db.scalar(select(Tenant.id).where(Tenant.code == code)):
        raise ValueError(f"Ya existe una empresa con el código {code}")
    if db.scalar(select(Tenant.id).where(Tenant.schema_name == schema)):
        raise ValueError(f"El esquema {schema} ya pertenece a otra empresa; use otro nombre")
    if not explicit and schema_in_use(schema):
        raise ValueError(f"Ya existe un esquema {schema} en la base de datos; use otro nombre")
    init_db(schema)
    tenant = Tenant(code=code, name=name.strip(), schema_name=schema, is_demo=is_demo, is_active=True)
    db.add(tenant)
    db.flush()
    return tenant


def tenant_user_counts(schema: str) -> dict:
    from app.models import User

    with session_for(schema) as tdb:
        total = tdb.scalar(select(func.count(User.id))) or 0
        admins = tdb.scalar(select(func.count(User.id)).where(User.is_admin.is_(True), User.is_active.is_(True))) or 0
    return {"users": total, "admins": admins}
