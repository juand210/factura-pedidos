import enum
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.catalog import Item, PaymentMethod, ThirdParty
from app.models.user import utcnow


class MigrationStatus(str, enum.Enum):
    PENDING = "pending"    # aún no está en Firebird
    MIGRATED = "migrated"  # creada en Firebird (no se puede editar ni anular en la web)
    ERROR = "error"        # el último intento falló; se reintenta en el siguiente ciclo


class InvoiceStatus(str, enum.Enum):
    OPEN = "open"            # sin pagos
    PARTIAL = "partial"      # con abonos
    PAID = "paid"            # saldo en cero
    CANCELLED = "cancelled"  # anulada


class InvoiceHeader(Base):
    __tablename__ = "invoice_headers"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Tipo de factura elegido + consecutivo propio del tipo: F1-000001 (FV- sin tipo)
    number: Mapped[str | None] = mapped_column(String(20), unique=True, index=True)
    third_party_id: Mapped[int] = mapped_column(ForeignKey("third_parties.id"), index=True)
    issue_date: Mapped[date] = mapped_column(Date, index=True)
    due_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)

    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    discount_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    tax_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    paid_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    # Saldo de la factura en la cartera de SAI (CARPRO); None = aún no llega. Si el cliente paga en
    # SAI (recibo de caja) el saldo baja y la factura queda abonada / pagada también en la web.
    sai_balance: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    status: Mapped[str] = mapped_column(String(20), default=InvoiceStatus.OPEN.value, index=True)
    # Forma de pago a crédito con la que queda el saldo no pagado (obligatoria si hay saldo)
    credit_method_id: Mapped[int | None] = mapped_column(ForeignKey("payment_methods.id"))
    # Formas de pago a crédito con su valor: [{"method_id", "code", "name", "days", "amount"}]
    credit_parts: Mapped[list | None] = mapped_column(JSON)
    # Pedido (ya sincronizado con SAI) del que sale la factura
    order_id: Mapped[int | None] = mapped_column(ForeignKey("order_headers.id"), index=True)
    doc_type: Mapped[str | None] = mapped_column(String(5))    # TIPDOC.CLASE elegido (TIPO = 'FA'); None = el del migrador
    sai_user: Mapped[str | None] = mapped_column(String(10))   # FATIPDOC.ID_USUARIO del usuario que la creó
    warehouse: Mapped[str | None] = mapped_column(String(10))  # bodega (OEDET.LOCATION); None = la del tipo

    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    # Migración a Firebird (la hace el servicio migrador local)
    migration_status: Mapped[str] = mapped_column(
        String(20), default=MigrationStatus.PENDING.value, server_default=MigrationStatus.PENDING.value, index=True
    )
    migration_ref: Mapped[str | None] = mapped_column(String(40))      # documento en Firebird, ej. F1-749
    migration_error: Mapped[str | None] = mapped_column(Text)
    migration_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    migrated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    third_party: Mapped[ThirdParty] = relationship(lazy="joined")
    credit_method: Mapped[PaymentMethod | None] = relationship(lazy="joined")
    order: Mapped["OrderHeader | None"] = relationship(lazy="joined")  # noqa: F821
    details: Mapped[list["InvoiceDetail"]] = relationship(
        back_populates="invoice",
        cascade="all, delete-orphan",
        order_by="InvoiceDetail.line",
    )
    payments: Mapped[list["Payment"]] = relationship(  # noqa: F821
        back_populates="invoice",
        order_by="Payment.id",
    )

    @property
    def balance(self) -> Decimal:
        return (self.total or Decimal(0)) - (self.paid_total or Decimal(0))


class InvoiceDetail(Base):
    __tablename__ = "invoice_details"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoice_headers.id", ondelete="CASCADE"), index=True)
    line: Mapped[int] = mapped_column(Integer)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    description: Mapped[str] = mapped_column(String(250))
    price_list: Mapped[str | None] = mapped_column(String(10))  # lista de precio usada (PRICE, PRICE1, ...)
    warehouse: Mapped[str | None] = mapped_column(String(10))   # bodega de la línea (OEDET.LOCATION)
    # Línea del pedido que se factura (PEDIDOD.CONTEO en SAI)
    order_detail_id: Mapped[int | None] = mapped_column(ForeignKey("order_details.id"), index=True)
    # "Para cambio" (bonificado): se entrega sin cobro; bonus_value = valor de referencia (TOTALBONO)
    is_bonus: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    bonus_value: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, server_default="0")

    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    discount_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)

    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 2))         # cantidad * precio
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2))            # subtotal - descuento + impuesto

    invoice: Mapped[InvoiceHeader] = relationship(back_populates="details")
    item: Mapped[Item] = relationship(lazy="joined")
    order_detail: Mapped["OrderDetail | None"] = relationship(lazy="joined")  # noqa: F821
