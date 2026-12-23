from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import Money, ORMModel, PublicText
from app.schemas.catalog import PaymentMethodOut, PriceListOut
from app.schemas.payment import PaymentIn, PaymentOut

MAX_AMOUNT = Decimal("9999999999999999")


# ── Entrada ───────────────────────────────────────────────────────────────────

class InvoiceDetailIn(BaseModel):
    item_id: int
    price_list: str | None = Field(None, max_length=10)  # si el ítem tiene listas, el precio sale de ahí
    warehouse: str | None = Field(None, max_length=10)   # bodega de la línea; vacío = la de la factura
    description: str | None = Field(None, max_length=250)
    quantity: Decimal = Field(gt=0, le=MAX_AMOUNT)
    unit_price: Decimal = Field(ge=0, le=MAX_AMOUNT)
    discount_rate: Decimal = Field(Decimal(0), ge=0, le=100)
    # Línea del pedido que se factura (solo con order_id)
    order_detail_id: int | None = None
    # "Para cambio": se factura sin cobro (precio 0); se guarda el valor de referencia
    is_bonus: bool = False


class CreditPartIn(BaseModel):
    payment_method_id: int
    amount: Decimal = Field(gt=0, le=Decimal("9999999999999999"))


class CreditPartOut(BaseModel):
    method_id: int
    code: str
    name: str
    days: int | None = None
    amount: Decimal


class InvoiceIn(BaseModel):
    third_party_id: int
    issue_date: date
    due_date: date | None = None
    notes: str | None = Field(None, max_length=1000)
    details: list[InvoiceDetailIn] = Field(min_length=1, max_length=500)
    # Forma de pago a crédito para el saldo (obligatoria si los pagos no cubren el total)
    credit_method_id: int | None = None
    # Pagos de contado que se registran junto con la factura
    payments: list[PaymentIn] = Field(default_factory=list, max_length=20)
    # Formas de pago a crédito con su valor (pagos + créditos = total de la factura)
    credits: list[CreditPartIn] = Field(default_factory=list, max_length=20)
    # Pedido de la web (ya sincronizado con SAI) que se factura
    order_id: int | None = None
    doc_type: str | None = Field(None, max_length=5)    # se ignora: el tipo sale del usuario de facturación de SAI
    warehouse: str | None = Field(None, max_length=10)  # bodega; vacío = la del pedido o la del tipo

    @model_validator(mode="after")
    def check_dates(self):
        if self.due_date and self.due_date < self.issue_date:
            raise ValueError("La fecha de vencimiento no puede ser anterior a la fecha de la factura")
        return self


# ── Salida ────────────────────────────────────────────────────────────────────

class ThirdPartyRef(ORMModel):
    id: int
    identification: str
    name: str


class ItemRef(ORMModel):
    id: int
    code: str
    name: str
    tax_rate: Money
    price_lists: list[PriceListOut] = []
    is_inventory: bool = False
    stock: Money = 0


class InvoiceDetailOut(ORMModel):
    id: int
    line: int
    item: ItemRef
    price_list: str | None = None
    warehouse: str | None = None
    description: str
    quantity: Money
    unit_price: Money
    discount_rate: Money
    tax_rate: Money
    subtotal: Money
    discount_amount: Money
    tax_amount: Money
    total: Money
    order_detail_id: int | None = None
    is_bonus: bool = False
    bonus_value: Money = 0


class OrderRef(ORMModel):
    id: int
    number: str
    migration_ref: str | None = None


class InvoiceSummaryOut(ORMModel):
    id: int
    number: str
    third_party: ThirdPartyRef
    issue_date: date
    due_date: date | None = None
    total: Money
    paid_total: Money
    balance: Money
    status: str
    migration_status: str
    migration_ref: str | None = None


class InvoiceOut(InvoiceSummaryOut):
    notes: str | None = None
    subtotal: Money
    discount_total: Money
    tax_total: Money
    created_at: datetime
    migration_error: PublicText = None
    migrated_at: datetime | None = None
    credit_method: PaymentMethodOut | None = None
    credit_parts: list[CreditPartOut] | None = None
    order: OrderRef | None = None
    doc_type: str | None = None
    warehouse: str | None = None
    details: list[InvoiceDetailOut]
    payments: list[PaymentOut]


class InvoicePage(BaseModel):
    items: list[InvoiceSummaryOut]
    total: int


class InvoiceSummary(BaseModel):
    count: int
    billed: Money      # total facturado (sin anuladas)
    paid: Money
    balance: Money     # cartera pendiente
    by_status: dict[str, int]
