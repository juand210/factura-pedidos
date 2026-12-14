"""Conexión a PostgreSQL y empresas (multiempresa por esquema).

Cada empresa (tenant) tiene su propio esquema con todas sus tablas. Los modelos se
declaran en un esquema genérico ("tenant") que cada sesión traduce al esquema de la
empresa con schema_translate_map. Las empresas, los superadministradores y la bitácora
viven en el esquema public.
"""
import re
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Integer, MetaData, String, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.pool import NullPool

from app.config import settings

TENANT = "tenant"  # esquema genérico de los modelos; se traduce al de la empresa en cada sesión
SCHEMA_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
RESERVED_SCHEMAS = {"public", "information_schema", TENANT}

_pool_args = (
    {"poolclass": NullPool}
    if settings.DB_SERVERLESS
    else {"pool_pre_ping": True, "pool_size": settings.DB_POOL_SIZE, "max_overflow": settings.DB_MAX_OVERFLOW}
)

engine = create_engine(
    settings.database_url,
    **_pool_args,
    echo=settings.DB_ECHO,
    # Con PgBouncer (pooler de Neon) se desactivan los prepared statements automáticos
    # de psycopg, porque cada transacción puede caer en otra conexión del servidor
    connect_args={"prepare_threshold": None} if settings.uses_pgbouncer else {},
)


class Base(DeclarativeBase):
    # Las tablas y sus llaves foráneas quedan calificadas con el esquema (no dependen de
    # search_path, que el pooler de Neon no conserva); "tenant" se traduce por sesión.
    metadata = MetaData(schema=TENANT)


class SettingsBase(DeclarativeBase):
    """Tablas comunes a todas las empresas (esquema public)."""
    metadata = MetaData(schema="public")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Tenant(SettingsBase):
    """Empresa cliente. Su código va en la URL del frontend: /<code>/invoices"""
    __tablename__ = "tenants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(150))
    schema_name: Mapped[str] = mapped_column(String(63), unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    # Solo se guarda el SHA-256 de la clave del migrador; la clave se muestra una vez al generarla
    migrator_key_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    migrator_key_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class PlatformAdmin(SettingsBase):
    """Superadministrador: crea empresas y administra sus claves desde /admin."""
    __tablename__ = "platform_admins"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    hashed_password: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class AppSettingLog(SettingsBase):
    """Bitácora de /admin (quién, cuándo, qué)."""
    __tablename__ = "app_settings_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(50))
    old_value: Mapped[str | None] = mapped_column(String(200))
    new_value: Mapped[str] = mapped_column(String(200))
    changed_by: Mapped[str | None] = mapped_column(String(150))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


def check_schema(schema: str) -> str:
    if not SCHEMA_RE.match(schema or "") or schema in RESERVED_SCHEMAS or schema.startswith("pg_"):
        raise ValueError(f"Esquema inválido: {schema!r}")
    return schema


def bind_for(schema: str):
    return engine.execution_options(schema_translate_map={TENANT: check_schema(schema)})


def session_for(schema: str) -> Session:
    """Sesión cuyas consultas van al esquema de una empresa (las tablas de public siguen en public)."""
    db = Session(bind=bind_for(schema), autoflush=False, expire_on_commit=False)
    db.info["schema"] = schema
    return db


def public_session() -> Session:
    """Sesión solo para las tablas de public (empresas, superadministradores, bitácora)."""
    return Session(bind=engine, autoflush=False, expire_on_commit=False)


def init_public() -> None:
    SettingsBase.metadata.create_all(bind=engine)


# Columnas agregadas a tablas que ya existían (create_all no altera tablas existentes).
# Se aplican con ADD COLUMN IF NOT EXISTS al iniciar o con: python -m app.cli init-db
COLUMN_UPGRADES = [
    ("third_parties", "price_level", "VARCHAR(10)"),
    ("third_parties", "salesman_code", "INTEGER"),
    ("third_parties", "payment_method_code", "VARCHAR(20)"),
    ("users", "salesman_code", "INTEGER"),
    ("users", "warehouse", "VARCHAR(10)"),
    ("users", "price_list", "VARCHAR(10)"),
    ("users", "own_customers_only", "BOOLEAN NOT NULL DEFAULT false"),
    ("invoice_headers", "order_id", 'INTEGER REFERENCES "{schema}".order_headers(id)'),
    ("invoice_details", "order_detail_id", 'INTEGER REFERENCES "{schema}".order_details(id)'),
    ("invoice_details", "is_bonus", "BOOLEAN NOT NULL DEFAULT false"),
    ("invoice_details", "bonus_value", "NUMERIC(18, 2) NOT NULL DEFAULT 0"),
    ("order_headers", "doc_type", "VARCHAR(5)"),
    ("invoice_headers", "doc_type", "VARCHAR(5)"),
    ("invoice_headers", "warehouse", "VARCHAR(10)"),
    ("users", "sai_user", "VARCHAR(10)"),
    ("order_headers", "sai_user", "VARCHAR(10)"),
    ("invoice_headers", "sai_user", "VARCHAR(10)"),
    ("invoice_headers", "credit_parts", "JSON"),
    ("salesmen", "identification", "VARCHAR(30)"),
    ("salesmen", "in_sai", "BOOLEAN NOT NULL DEFAULT true"),
    ("salesmen", "sai_status", "VARCHAR(10) NOT NULL DEFAULT 'synced'"),
    ("salesmen", "sai_error", "TEXT"),
    ("order_details", "warehouse", "VARCHAR(10)"),
    ("invoice_details", "warehouse", "VARCHAR(10)"),
    ("third_parties", "credit_limit", "NUMERIC(18, 2) NOT NULL DEFAULT 0"),
    ("items", "stock_by_warehouse", "JSON"),
    ("invoice_headers", "sai_balance", "NUMERIC(18, 2)"),
]


def upgrade_columns(schema: str) -> None:
    check_schema(schema)
    with engine.begin() as conn:
        for table, column, ddl in COLUMN_UPGRADES:
            conn.execute(text(
                f'ALTER TABLE "{schema}".{table} ADD COLUMN IF NOT EXISTS {column} {ddl.format(schema=schema)}'
            ))
        for table, column in (("invoice_headers", "order_id"), ("invoice_details", "order_detail_id")):
            conn.execute(text(f'CREATE INDEX IF NOT EXISTS ix_{table}_{column} ON "{schema}".{table} ({column})'))


def init_db(schema: str) -> None:
    """Crea el esquema de una empresa con sus tablas (y las tablas comunes de public)."""
    from app import models  # noqa: F401  registra los modelos en Base.metadata

    check_schema(schema)
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
    Base.metadata.create_all(bind=bind_for(schema))
    upgrade_columns(schema)
    init_public()


def tenant_schemas() -> list[str]:
    try:
        with public_session() as db:
            return [t.schema_name for t in db.query(Tenant).order_by(Tenant.id)]
    except Exception:
        return []  # la tabla aún no existe
