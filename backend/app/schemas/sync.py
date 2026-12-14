"""Contratos de la API de sincronización con el migrador local (Firebird)."""
from datetime import date
from decimal import Decimal

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import Money


# ── Catálogos: Firebird -> nube ───────────────────────────────────────────────

class ThirdPartySync(BaseModel):
    identification: str = Field(min_length=1, max_length=30)
    name: str = Field(min_length=1, max_length=200)
    email: str | None = Field(None, max_length=150)
    phone: str | None = Field(None, max_length=50)
    address: str | None = Field(None, max_length=250)
    price_level: str | None = Field(None, max_length=10)        # CUST.NIVEL (1-6)
    salesman_code: int | None = None                              # CUST.IDVEND
    payment_method_code: str | None = Field(None, max_length=20)  # forma de pago del cliente (FOR_PAGO.CONCEPTO)
    credit_limit: Decimal = Field(Decimal(0), ge=0)              # CUST.CREDITLMT (0 = sin límite)
    is_active: bool = True


class BranchSync(BaseModel):
    identification: str = Field(min_length=1, max_length=30)
    code: int = Field(ge=0)
    name: str | None = Field(None, max_length=200)
    address: str | None = Field(None, max_length=250)
    phone: str | None = Field(None, max_length=50)
    city: str | None = Field(None, max_length=100)
    is_active: bool = True


class BranchBatch(BaseModel):
    items: list[BranchSync] = Field(max_length=5000)


class SalesmanSync(BaseModel):
    code: int
    name: str = Field(min_length=1, max_length=150)
    phone: str | None = Field(None, max_length=50)
    identification: str | None = Field(None, max_length=30)
    is_active: bool = True


class SalesmanResult(BaseModel):
    """Resultado de grabar en SAI un vendedor creado o modificado en la web."""
    success: bool
    message: str | None = Field(None, max_length=2000)


class BillingUserSync(BaseModel):
    """FATIPDOC: usuario de facturación de SAI."""
    code: str = Field(min_length=1, max_length=10)
    name: str = Field("", max_length=150)
    invoice_type: str | None = Field(None, max_length=5)
    order_type: str | None = Field(None, max_length=5)
    warehouse: str | None = Field(None, max_length=10)
    branch: int | None = None
    is_active: bool = True


class BillingUserBatch(BaseModel):
    """Lista completa: los usuarios que no vienen quedan inactivos."""
    items: list[BillingUserSync] = Field(max_length=1000)


class SalesmanBatch(BaseModel):
    items: list[SalesmanSync] = Field(max_length=1000)


class DocumentTypeSync(BaseModel):
    """TIPDOC.CLASE con TIPO = 'FA' (invoice) o 'PE' (order)."""
    code: str = Field(min_length=1, max_length=5)
    name: str = Field("", max_length=150)
    kind: Literal["invoice", "order"]
    is_default: bool = False


class DocumentTypeBatch(BaseModel):
    """Lista completa: los tipos que no vienen quedan inactivos."""
    items: list[DocumentTypeSync] = Field(max_length=500)


class WarehouseSync(BaseModel):
    code: str = Field(min_length=1, max_length=10)
    name: str = Field("", max_length=150)
    is_default: bool = False


class WarehouseBatch(BaseModel):
    """Lista completa: las bodegas que no vienen quedan inactivas."""
    items: list[WarehouseSync] = Field(max_length=1000)


class ReceivableSync(BaseModel):
    identification: str = Field(min_length=1, max_length=30)
    doc_type: str = Field(min_length=1, max_length=10)
    doc_number: str = Field(min_length=1, max_length=20)
    installment: int = 1
    branch_code: int = 0
    issue_date: date | None = None
    due_date: date | None = None
    balance: Decimal


class ReceivableBatch(BaseModel):
    items: list[ReceivableSync] = Field(max_length=5000)
    reset: bool = False  # primer lote del envío: borra la cartera anterior
    final: bool = True   # último lote: con la cartera completa se actualiza el saldo de las facturas


class PriceListSync(BaseModel):
    code: str = Field(min_length=1, max_length=10)
    name: str = Field(min_length=1, max_length=50)
    price: Decimal = Field(ge=0)


class ItemSync(BaseModel):
    code: str = Field(min_length=1, max_length=30)
    name: str = Field(min_length=1, max_length=200)
    unit_price: Decimal = Field(Decimal(0), ge=0)
    price_lists: list[PriceListSync] = Field(default_factory=list, max_length=10)
    tax_rate: Decimal = Field(Decimal(0), ge=0, le=100)
    is_inventory: bool = False
    is_active: bool = True


class StockSync(BaseModel):
    code: str = Field(min_length=1, max_length=30)
    stock: Decimal
    warehouses: dict[str, Decimal] | None = None   # existencias por bodega (ITEMACT.LOCATION)


class StockBatch(BaseModel):
    items: list[StockSync] = Field(max_length=5000)


class PaymentMethodSync(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=100)
    kind: str = Field("cash", pattern="^(cash|credit)$")
    days: int = Field(0, ge=0, le=3650)
    is_active: bool = True


class ThirdPartyBatch(BaseModel):
    items: list[ThirdPartySync] = Field(max_length=1000)


class ItemBatch(BaseModel):
    items: list[ItemSync] = Field(max_length=1000)


class PaymentMethodBatch(BaseModel):
    items: list[PaymentMethodSync] = Field(max_length=1000)


class UpsertResult(BaseModel):
    received: int
    created: int
    updated: int
    unchanged: int


# ── Facturas: nube -> Firebird ────────────────────────────────────────────────

class ThirdPartyRefSync(BaseModel):
    identification: str
    name: str


class InvoiceDetailSync(BaseModel):
    line: int
    warehouse: str | None = None    # bodega de la línea (None = la de la factura)
    order_line: int | None = None   # PEDIDOD.CONTEO de la línea del pedido facturada
    is_bonus: bool = False
    bonus_value: Money = 0
    item_code: str
    description: str
    quantity: Money
    unit_price: Money
    discount_rate: Money
    discount_amount: Money
    tax_rate: Money
    tax_amount: Money
    subtotal: Money   # cantidad * precio (antes de descuento)
    total: Money


class PaymentSync(BaseModel):
    id: int
    method_code: str
    method_name: str
    payment_date: date
    amount: Money
    reference: str | None = None


class InvoiceOrderSync(BaseModel):
    """Pedido de SAI que se factura (para OE.TIPO_PEDIDO / OEDET.NUMERO_PEDIDO / PEDFACT)."""
    number: str
    sai_type: str
    sai_number: int
    branch_code: int
    salesman_code: int | None = None
    customer_po: str | None = None


class InvoiceSync(BaseModel):
    id: int
    number: str
    issue_date: date
    due_date: date | None = None
    notes: str | None = None
    subtotal: Money
    discount_total: Money
    tax_total: Money
    total: Money
    paid_total: Money
    credit_method_code: str | None = None   # FOR_PAGO.CONCEPTO para el saldo (facturas anteriores)
    credit_parts: list[dict] = []           # [{"method_code", "amount"}] formas de pago a crédito con su valor
    doc_type: str | None = None             # TIPDOC.CLASE elegido en la web (None = el del migrador)
    sai_user: str | None = None             # FATIPDOC.ID_USUARIO del usuario web que lo creó
    warehouse: str | None = None            # bodega elegida en la web (None = la del tipo de documento)
    migration_attempts: int
    third_party: ThirdPartyRefSync
    order: InvoiceOrderSync | None = None
    details: list[InvoiceDetailSync]
    payments: list[PaymentSync]


class MigrationResult(BaseModel):
    success: bool
    document_ref: str | None = Field(None, max_length=40)   # ej. F1-749
    message: str | None = Field(None, max_length=2000)


# ── Pedidos: nube -> Firebird (PEDIDOE / PEDIDOD) ─────────────────────────────

class OrderDetailSync(BaseModel):
    line: int
    warehouse: str | None = None    # bodega de la línea (None = la del pedido)
    item_code: str
    description: str
    notes: str | None = None
    is_bonus: bool
    quantity: Money
    unit_price: Money
    discount_rate: Money
    discount_amount: Money
    tax_rate: Money
    tax_amount: Money
    subtotal: Money
    total: Money


class OrderSync(BaseModel):
    id: int
    number: str
    order_date: date
    delivery_date: date | None = None
    notes: str | None = None
    customer_po: str | None = None
    branch_code: int
    salesman_code: int | None = None
    warehouse: str | None = None
    doc_type: str | None = None             # TIPDOC.CLASE elegido en la web (None = el del migrador)
    sai_user: str | None = None             # FATIPDOC.ID_USUARIO del usuario web que lo creó
    payment_method_code: str | None = None
    created_by: str
    subtotal: Money
    discount_total: Money
    tax_total: Money
    total: Money
    bonus_total: Money
    migration_attempts: int
    third_party: ThirdPartyRefSync
    details: list[OrderDetailSync]


class OrderMigrationResult(BaseModel):
    success: bool
    document_ref: str | None = Field(None, max_length=40)   # ej. PE-1532
    sai_type: str | None = Field(None, max_length=5)
    sai_number: int | None = None
    message: str | None = Field(None, max_length=2000)
