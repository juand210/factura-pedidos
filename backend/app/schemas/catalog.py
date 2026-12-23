from datetime import date

from pydantic import AliasChoices, BaseModel, Field

from app.schemas.common import Money, ORMModel, PublicText


class PriceListOut(BaseModel):
    code: str
    name: str
    price: Money


class ItemOut(ORMModel):
    id: int
    code: str
    name: str
    unit_price: Money
    price_lists: list[PriceListOut] = []
    tax_rate: Money
    is_inventory: bool = False
    stock: Money = 0
    stock_by_warehouse: dict[str, float] | None = None
    is_active: bool


class ThirdPartyOut(ORMModel):
    id: int
    identification: str
    name: str
    email: str | None = None
    phone: str | None = None
    address: str | None = None
    price_level: str | None = None
    salesman_code: int | None = None
    payment_method_code: str | None = None
    credit_limit: Money = 0
    is_active: bool


class PaymentMethodOut(ORMModel):
    id: int
    code: str
    name: str
    kind: str = "cash"
    days: int = 0
    is_active: bool


class BranchOut(ORMModel):
    code: int
    name: str | None = None
    address: str | None = None
    phone: str | None = None
    city: str | None = None


class DocumentTypeOut(ORMModel):
    code: str
    name: str
    kind: str
    is_default: bool


class WarehouseOut(ORMModel):
    code: str
    name: str
    is_default: bool


class PriceListOption(BaseModel):
    code: str
    name: str


class SalesmanOut(ORMModel):
    code: int
    name: str
    phone: str | None = None
    identification: str | None = None
    is_active: bool
    synced: bool = Field(True, validation_alias=AliasChoices("in_sai", "synced"))
    sync_status: str = Field("synced", validation_alias=AliasChoices("sai_status", "sync_status"))
    sync_error: PublicText = Field(None, validation_alias=AliasChoices("sai_error", "sync_error"))


class SalesmanIn(BaseModel):
    """Vendedor creado o modificado en la web (VENDEDOR de SAI: NOMBRE es de 30 caracteres)."""
    code: int | None = Field(None, ge=1, le=32767)   # vacío = el siguiente disponible
    name: str = Field(min_length=1, max_length=30)
    phone: str | None = Field(None, max_length=16)
    identification: str | None = Field(None, max_length=30)
    is_active: bool = True


class BillingUserOut(ORMModel):
    code: str
    name: str
    invoice_type: str | None = None
    order_type: str | None = None
    warehouse: str | None = None
    branch: int | None = None
    is_active: bool


class ReceivableOut(ORMModel):
    doc_type: str
    doc_number: str
    installment: int
    branch_code: int
    issue_date: date | None = None
    due_date: date | None = None
    balance: Money


class ReceivablesSummary(BaseModel):
    items: list[ReceivableOut]
    total: Money
    overdue: Money        # saldo vencido a hoy
    overdue_count: int
    updated_at: str | None = None
    credit_limit: Money = 0          # cupo del cliente (0 = sin límite)
    credit_blocked: bool = False     # el saldo de cartera supera el cupo: no se le puede vender
