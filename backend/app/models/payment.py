from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.catalog import PaymentMethod
from app.models.invoice import InvoiceHeader
from app.models.user import utcnow


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoice_headers.id"), index=True)
    payment_method_id: Mapped[int] = mapped_column(ForeignKey("payment_methods.id"))
    payment_date: Mapped[date] = mapped_column(Date, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    reference: Mapped[str | None] = mapped_column(String(100))
    notes: Mapped[str | None] = mapped_column(Text)

    # Los pagos no se borran: se anulan para conservar la trazabilidad
    is_voided: Mapped[bool] = mapped_column(Boolean, default=False)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Se llena cuando el pago se graba en Firebird junto con su factura
    migrated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    invoice: Mapped[InvoiceHeader] = relationship(back_populates="payments")
    payment_method: Mapped[PaymentMethod] = relationship(lazy="joined")

    @property
    def invoice_number(self) -> str | None:
        return self.invoice.number if self.invoice else None

    @property
    def third_party_name(self) -> str | None:
        return self.invoice.third_party.name if self.invoice else None
