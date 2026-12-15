"""Configuración de la aplicación.

Los valores se leen del archivo backend/.env (o de variables de entorno, que
tienen prioridad). Los valores de esta clase son solo los predeterminados.
"""
import logging
import os

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

logger = logging.getLogger(__name__)

DEFAULT_SECRET = "change-me"
# Vercel define VERCEL=1: allá cada petición puede caer en otra instancia (sin pool propio ni tablas al arrancar)
ON_VERCEL = bool(os.environ.get("VERCEL"))


class Settings(BaseSettings):
    APP_NAME: str = "App Facturas API"

    # ── Base de datos PostgreSQL ──────────────────────────────────────────────
    DB_HOST: str = "127.0.0.1"
    DB_PORT: int = 5432
    DB_NAME: str = "app_facturas"
    DB_USER: str = "postgres"
    DB_PASSWORD: str = ""
    DB_SSLMODE: str = ""          # require en Azure Database for PostgreSQL (vacío en local)
    DB_CHANNEL_BINDING: str = ""  # solo si el servidor lo exige
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10
    DB_ECHO: bool = False  # true = imprime el SQL en consola
    # Sin pool propio (cada petición abre y cierra su conexión). En un servidor de Azure (VM o App
    # Service) se deja en false: el backend es un proceso permanente y mantiene su propio pool.
    # En Vercel queda en true solo.
    DB_SERVERLESS: bool = ON_VERCEL
    # PgBouncer en modo transacción (p. ej. el PgBouncer integrado de Azure, puerto 6432): desactiva
    # los prepared statements automáticos de psycopg
    DB_PGBOUNCER: bool = False
    # Crear o completar las tablas (public y de cada empresa) al arrancar
    AUTO_INIT_DB: bool | None = None

    # production = exige SECRET_KEY propio; development = solo advierte
    APP_ENV: str = "development"
    # Carpeta con el frontend compilado (npm run build -> frontend/dist). Si existe, el backend sirve
    # también la página web: un solo servidor en Azure para /api, /admin y la app (/<empresa>/...)
    FRONTEND_DIR: str = ""

    # Opcional: URL completa. Si se define, reemplaza los DB_*
    DATABASE_URL: str | None = None

    # ── Seguridad / JWT ───────────────────────────────────────────────────────
    SECRET_KEY: str = DEFAULT_SECRET
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480

    CORS_ORIGINS: str = "http://localhost:5173"
    # URL pública del frontend; /admin la usa para mostrar el enlace de cada empresa (/<código>).
    # Vacía = el mismo dominio del backend (frontend servido desde FRONTEND_DIR)
    FRONTEND_URL: str = ""
    DOCS_ENABLED: bool = True  # Swagger en /docs (los endpoints igual exigen JWT); false para ocultarlo

    LOGIN_MAX_ATTEMPTS: int = 5
    LOGIN_LOCK_MINUTES: int = 5

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def normalize_db_url(cls, v: str | None) -> str | None:
        # Al copiarla de Neon suele venir con espacios, saltos de línea o comillas
        v = (v or "").strip().strip("'\"").strip()
        if not v:
            return None
        # Los proveedores entregan postgres:// o postgresql://; SQLAlchemy necesita el driver
        if v.startswith("postgres://"):
            return v.replace("postgres://", "postgresql+psycopg://", 1)
        if v.startswith("postgresql://"):
            return v.replace("postgresql://", "postgresql+psycopg://", 1)
        return v

    @property
    def database_url(self) -> str | URL:
        if self.DATABASE_URL:
            return self.DATABASE_URL
        query = {}
        if self.DB_SSLMODE:
            query["sslmode"] = self.DB_SSLMODE
        if self.DB_CHANNEL_BINDING:
            query["channel_binding"] = self.DB_CHANNEL_BINDING
        # URL.create escapa caracteres especiales de la contraseña (@, :, /, #...)
        return URL.create(
            "postgresql+psycopg",
            username=self.DB_USER,
            password=self.DB_PASSWORD,
            host=self.DB_HOST,
            port=self.DB_PORT,
            database=self.DB_NAME,
            query=query,
        )

    @property
    def uses_pgbouncer(self) -> bool:
        # PgBouncer en modo transacción: explícito, hosts "-pooler" o el puerto 6432 de Azure
        host = self.DATABASE_URL or self.DB_HOST
        return self.DB_PGBOUNCER or "-pooler" in host or ":6432" in host or self.DB_PORT == 6432

    @property
    def auto_init_db(self) -> bool:
        return self.AUTO_INIT_DB if self.AUTO_INIT_DB is not None else not self.DB_SERVERLESS

    @property
    def docs_enabled(self) -> bool:
        return self.DOCS_ENABLED

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


settings = Settings()

if settings.SECRET_KEY == DEFAULT_SECRET or len(settings.SECRET_KEY) < 32:
    if settings.DB_SERVERLESS or settings.APP_ENV.lower() == "production":
        # En producción no se arranca con la clave por defecto: cualquiera podría firmar tokens
        raise RuntimeError("Defina la variable de entorno SECRET_KEY (mínimo 32 caracteres)")
    logger.warning("SECRET_KEY inseguro: defina un valor largo y aleatorio en el archivo .env")
