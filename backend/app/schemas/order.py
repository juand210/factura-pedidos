from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.catalog import PaymentMethodOut
from app.schemas.common import Money, ORMModel, PublicText
from app.schemas.invoice import ItemRef, ThirdPartyRef

MAX_AMOUNT = Decimal("9999999999999999")


# ── Entrada ───────────────────────────────────────────────────────────────────

class OrderDetailIn(BaseModel):
    item_id: int
    quantity: Decimal = Field(gt=0, le=Decimal("99999999"))
    discount_rate: Decimal = Field(Decimal(0), ge=0, le=100)
    is_bonus: bool = False                     # "Cambio": no suma al total del pedido
    notes: str | None = Field(None, max_length=250)
    warehouse: str | None = Field(None, max_length=10)   # bodega de la línea; vacío = la del pedido
    price_list: str | None = Field(None, max_length=10)  # lista de la línea; vacío = la del pedido / usuario
    unit_price: Decimal | None = Field(None, ge=0, le=MAX_AMOUNT)  # digitado; vacío = el de la lista


class OrderIn(BaseModel):
    third_party_id: int
    branch_code: int = Field(0, ge=0)
    order_date: date
    delivery_date: date | None = None
    notes: str | None = Field(None, max_length=500)
    customer_po: str | None = Field(None, max_length=40)
    payment_method_id: int | None = None
    doc_type: str | None = Field(None, max_length=5)    # tipo de pedido de SAI (TIPO = 'PE'); vacío = el por defecto
    warehouse: str | None = Field(None, max_length=10)  # bodega; vacío = la del usuario o la del tipo
    price_list: str | None = Field(None, max_length=10)  # lista de precios; vacío = la del usuario / nivel del cliente
    details: list[OrderDetailIn] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def check_dates(self):
        if self.delivery_date and self.delivery_date < self.order_date:
            raise ValueError("La fecha de entrega no puede ser anterior a la fecha del pedido")
        return self


# ── Salida ────────────────────────────────────────────────────────────────────

class OrderDetailOut(ORMModel):
    id: int
    line: int
    item: ItemRef
    description: str
    price_list: str | None = None
    warehouse: str | None = None
    notes: str | None = None
    is_bonus: bool
    quantity: Money
    unit_price: Money
    discount_rate: Money
    tax_rate: Money
    subtotal: Money
    discount_amount: Money
    tax_amount: Money
    total: Money
    invoiced_qty: Money
    pending_qty: Money


class UserRef(ORMModel):
    username: str
    full_name: str


class OrderSummaryOut(ORMModel):
    id: int
    number: str
    third_party: ThirdPartyRef
    branch_code: int
    order_date: date
    delivery_date: date | None = None
    total: Money
    bonus_total: Money
    status: str
    migration_status: str
    migration_ref: str | None = None
    created_by: UserRef


class OrderOut(OrderSummaryOut):
    notes: str | None = None
    customer_po: str | None = None
    subtotal: Money
    discount_total: Money
    tax_total: Money
    salesman_code: int | None = None
    warehouse: str | None = None
    doc_type: str | None = None
    payment_method: PaymentMethodOut | None = None
    created_at: datetime
    migration_error: PublicText = None
    migrated_at: datetime | None = None
    details: list[OrderDetailOut]
    branch: dict | None = None          # dirección de envío elegida
    invoices: list[dict] = []           # facturas de la web que cargaron este pedido


class OrderPage(BaseModel):
    items: list[OrderSummaryOut]
    total: int


class OrderSummary(BaseModel):
    count: int
    amount: Money            # total sin anulados
    today_amount: Money      # pedidos del día del usuario (pantalla de inicio de la app PHP)
    today_count: int
    by_status: dict[str, int]
    by_sync: dict[str, int]


class OrderAuditOut(ORMModel):
    id: int
    operation: str
    username: str | None = None
    created_at: datetime
    changes: dict

    @field_validator("changes")
    @classmethod
    def _changes(cls, v: dict) -> dict:
        # "sai" (documento que asignó el sistema contable) se entrega como "ref"
        return {("ref" if k == "sai" else k): val for k, val in (v or {}).items()}
