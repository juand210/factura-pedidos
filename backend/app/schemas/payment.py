from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from app.schemas.catalog import PaymentMethodOut
from app.schemas.common import Money, ORMModel


class PaymentIn(BaseModel):
    payment_method_id: int
    payment_date: date
    amount: Decimal = Field(gt=0, le=Decimal("9999999999999999"))
    reference: str | None = Field(None, max_length=100)
    notes: str | None = Field(None, max_length=1000)


class PaymentOut(ORMModel):
    id: int
    invoice_id: int
    invoice_number: str | None = None
    third_party_name: str | None = None
    payment_method: PaymentMethodOut
    payment_date: date
    amount: Money
    reference: str | None = None
    notes: str | None = None
    is_voided: bool
    voided_at: datetime | None = None
    migrated_at: datetime | None = None
    created_at: datetime


class PaymentPage(BaseModel):
    items: list[PaymentOut]
    total: int
    amount_total: Money = Decimal(0)  # suma de los pagos filtrados (sin anulados)
