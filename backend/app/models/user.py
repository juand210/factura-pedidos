from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(150), default="")
    hashed_password: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Solo los administradores pueden crear y modificar usuarios
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Configuración de pedidos (equivale a NOMBRES / FATIPDOC de la app de pedidos PHP)
    salesman_code: Mapped[int | None] = mapped_column(Integer)          # IDVEND del vendedor
    warehouse: Mapped[str | None] = mapped_column(String(10))           # bodega de los pedidos
    # Lista de precios: PRICE..PRICE5 fija, "C" = según el nivel del cliente, vacío = precio por defecto
    price_list: Mapped[str | None] = mapped_column(String(10))
    # Usuario de facturación de SAI (FATIPDOC.ID_USUARIO): con él se graban sus facturas y pedidos
    sai_user: Mapped[str | None] = mapped_column(String(10))
    own_customers_only: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
