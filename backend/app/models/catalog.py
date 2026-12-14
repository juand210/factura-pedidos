"""Catálogos que se cargan desde el servicio de migración externo.

La API solo los expone para lectura; el código / identificación es la llave
natural que debe usar el migrador para insertar o actualizar (upsert).
"""
from datetime import datetime
from decimal import Decimal

from datetime import date

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.user import utcnow


class Item(Base):
    __tablename__ = "items"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)  # precio por defecto (primera lista)
    # Precios de venta de SAI: [{"code": "PRICE", "name": "Precio de venta", "price": 1000.0}, {"code": "PRICE1", ...}]
    price_lists: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)  # porcentaje, ej. 19.00
    # Existencias: SUM(ITEMACT.QTY) en SAI, las actualiza el migrador casi en tiempo real
    is_inventory: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # ITEM.TIPO = 'I'
    stock: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=0, server_default="0")
    # Existencias por bodega (SUM(ITEMACT.QTY) por LOCATION): {"01": 176.0, "02": 1.0}
    stock_by_warehouse: Mapped[dict | None] = mapped_column(JSON)
    stock_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ThirdParty(Base):
    __tablename__ = "third_parties"

    id: Mapped[int] = mapped_column(primary_key=True)
    identification: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200), index=True)
    email: Mapped[str | None] = mapped_column(String(150))
    phone: Mapped[str | None] = mapped_column(String(50))
    address: Mapped[str | None] = mapped_column(String(250))
    # Datos comerciales de SAI (CUST): nivel de precios (1-6 = PRICE..PRICE5), vendedor y forma de pago
    price_level: Mapped[str | None] = mapped_column(String(10))
    salesman_code: Mapped[int | None] = mapped_column(Integer, index=True)
    payment_method_code: Mapped[str | None] = mapped_column(String(20))
    # Cupo de crédito (CUST.CREDITLMT); 0 = sin límite
    credit_limit: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ThirdPartyBranch(Base):
    """Sucursales / direcciones de envío del tercero (SHIPTO.SUCCLIENTE). La 0 es la principal."""
    __tablename__ = "third_party_branches"
    __table_args__ = (UniqueConstraint("third_party_id", "code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    third_party_id: Mapped[int] = mapped_column(ForeignKey("third_parties.id", ondelete="CASCADE"), index=True)
    code: Mapped[int] = mapped_column(Integer)
    name: Mapped[str | None] = mapped_column(String(200))
    address: Mapped[str | None] = mapped_column(String(250))
    phone: Mapped[str | None] = mapped_column(String(50))
    city: Mapped[str | None] = mapped_column(String(100))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class DocumentType(Base):
    """Tipos de documento de SAI (TIPDOC.CLASE) que se pueden usar desde la web:
    TIPO = 'FA' -> facturas (kind=invoice), TIPO = 'PE' -> pedidos (kind=order)."""
    __tablename__ = "document_types"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(5), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(150))
    kind: Mapped[str] = mapped_column(String(10), index=True)          # invoice | order
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)   # el configurado en el migrador
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Warehouse(Base):
    """Bodegas de SAI (ITEMACT.LOCATION / FATIPDOC.BODEGA)."""
    __tablename__ = "warehouses"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(10), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(150))
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Salesman(Base):
    """Vendedores de SAI (VENDEDOR.IDVEND). Llegan de SAI con el migrador y también se crean o
    modifican en la web: quedan en sai_status = 'pending' hasta que el migrador los graba en SAI."""
    __tablename__ = "salesmen"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(150))
    phone: Mapped[str | None] = mapped_column(String(50))
    identification: Mapped[str | None] = mapped_column(String(30))   # VENDEDOR.ID_N
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    in_sai: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # synced = igual que en SAI; pending = cambio hecho en la web que falta grabar en SAI
    sai_status: Mapped[str] = mapped_column(String(10), default="synced", server_default="synced")
    sai_error: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class BillingUser(Base):
    """Usuarios de facturación de SAI (FATIPDOC.ID_USUARIO): cada usuario web se asocia a uno.
    De ahí salen el ID_USUARIO de las facturas en SAI y, por defecto, sus tipos y bodega."""
    __tablename__ = "billing_users"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(10), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(150), default="")
    invoice_type: Mapped[str | None] = mapped_column(String(5))      # PREFIJO
    order_type: Mapped[str | None] = mapped_column(String(5))        # TIPO_PE
    warehouse: Mapped[str | None] = mapped_column(String(10))        # BODEGA
    branch: Mapped[int | None] = mapped_column(Integer)              # ID_SUCURSAL
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Receivable(Base):
    """Cartera del cliente en SAI (CARPRO con saldo): la reemplaza completa el migrador en cada envío."""
    __tablename__ = "receivables"

    id: Mapped[int] = mapped_column(primary_key=True)
    third_party_id: Mapped[int] = mapped_column(ForeignKey("third_parties.id", ondelete="CASCADE"), index=True)
    doc_type: Mapped[str] = mapped_column(String(10))      # CRUCE (tipo de la factura)
    doc_number: Mapped[str] = mapped_column(String(20))    # INVC
    installment: Mapped[int] = mapped_column(Integer, default=1)
    branch_code: Mapped[int] = mapped_column(Integer, default=0)
    issue_date: Mapped[date | None] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date)
    balance: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PaymentMethod(Base):
    __tablename__ = "payment_methods"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
    # cash = se usa para registrar pagos; credit = forma de pago del saldo (FOR_PAGO.CLASE CR)
    kind: Mapped[str] = mapped_column(String(10), default="cash", server_default="cash")
    days: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # plazo (FOR_PAGO.DIAS)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
