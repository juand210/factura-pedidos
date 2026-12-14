"""Pedidos de venta (equivalen a PEDIDOE / PEDIDOD de SAI).

Flujo: el vendedor crea el pedido en la web -> el migrador lo graba en SAI (PEDIDOE/PEDIDOD)
-> ya sincronizado, se puede cargar en una factura -> al facturar se descuentan las cantidades
pendientes y, cuando la factura pasa a SAI, el migrador marca el pedido como facturado allá
(PEDIDOD.QTYSHIP / ESTADO, PEDIDOE.PONUMBER, PEDFACT) igual que SAI al facturar un pedido.
"""
import enum
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.catalog import Item, PaymentMethod, ThirdParty
from app.models.invoice import MigrationStatus
from app.models.user import User, utcnow


class OrderStatus(str, enum.Enum):
    OPEN = "open"            # pendiente por facturar
    PARTIAL = "partial"      # facturado en parte
    INVOICED = "invoiced"    # facturado completo
    CANCELLED = "cancelled"  # anulado (solo antes de pasar a SAI)


class OrderHeader(Base):
    __tablename__ = "order_headers"

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str | None] = mapped_column(String(20), unique=True, index=True)  # tipo-consecutivo: PE-000001 (PW- sin tipo)
    third_party_id: Mapped[int] = mapped_column(ForeignKey("third_parties.id"), index=True)
    branch_code: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # SHIPTO.SUCCLIENTE
    order_date: Mapped[date] = mapped_column(Date, index=True)
    delivery_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    customer_po: Mapped[str | None] = mapped_column(String(40))  # orden de compra del cliente (OCNUMERO)

    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    discount_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    tax_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    bonus_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)  # líneas "para cambio" (BONOTOTAL)
    status: Mapped[str] = mapped_column(String(20), default=OrderStatus.OPEN.value, index=True)

    payment_method_id: Mapped[int | None] = mapped_column(ForeignKey("payment_methods.id"))  # PEDIDOE.CONCEPTO
    salesman_code: Mapped[int | None] = mapped_column(Integer)
    warehouse: Mapped[str | None] = mapped_column(String(10))
    doc_type: Mapped[str | None] = mapped_column(String(5))  # TIPDOC.CLASE elegido (TIPO = 'PE'); None = el del migrador
    sai_user: Mapped[str | None] = mapped_column(String(10))  # FATIPDOC.ID_USUARIO del usuario que lo creó

    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    # Sincronización con SAI (PEDIDOE / PEDIDOD)
    migration_status: Mapped[str] = mapped_column(
        String(20), default=MigrationStatus.PENDING.value, server_default=MigrationStatus.PENDING.value, index=True
    )
    migration_ref: Mapped[str | None] = mapped_column(String(40))  # ej. PE-1532
    sai_type: Mapped[str | None] = mapped_column(String(5))
    sai_number: Mapped[int | None] = mapped_column(Integer)
    migration_error: Mapped[str | None] = mapped_column(Text)
    migration_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    migrated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    third_party: Mapped[ThirdParty] = relationship(lazy="joined")
    payment_method: Mapped[PaymentMethod | None] = relationship(lazy="joined")
    created_by: Mapped[User] = relationship(lazy="joined")
    details: Mapped[list["OrderDetail"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="OrderDetail.line"
    )


class OrderDetail(Base):
    __tablename__ = "order_details"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("order_headers.id", ondelete="CASCADE"), index=True)
    line: Mapped[int] = mapped_column(Integer)  # PEDIDOD.CONTEO
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    description: Mapped[str] = mapped_column(String(250))
    price_list: Mapped[str | None] = mapped_column(String(10))
    warehouse: Mapped[str | None] = mapped_column(String(10))  # bodega de la línea (PEDIDOD.LOCATION)
    notes: Mapped[str | None] = mapped_column(String(250))  # comentario de la línea
    is_bonus: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # "Cambio" (BONO = S)

    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    discount_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    # Cantidad ya cargada en facturas de la web (no anuladas)
    invoiced_qty: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=0, server_default="0")

    order: Mapped[OrderHeader] = relationship(back_populates="details")
    item: Mapped[Item] = relationship(lazy="joined")

    @property
    def pending_qty(self) -> Decimal:
        return max((self.quantity or Decimal(0)) - (self.invoiced_qty or Decimal(0)), Decimal(0))


class OrderAudit(Base):
    """Bitácora del pedido (auditoria_pedidoe / auditoria_pedidod de la app PHP)."""
    __tablename__ = "order_audit"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("order_headers.id", ondelete="CASCADE"), index=True)
    operation: Mapped[str] = mapped_column(String(30))   # Creación | Modificación | Anulación | Facturación ...
    username: Mapped[str | None] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # {"header": {...}, "lines": [{"op": "Agregado|Modificado|Eliminado", "item": "...", ...}]}
    changes: Mapped[dict] = mapped_column(JSON, default=dict)
