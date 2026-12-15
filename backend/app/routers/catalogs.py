"""Catálogos de solo lectura (los alimenta el servicio de migración)."""
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Numeric, case, cast, func, or_, select
from sqlalchemy.orm import Session

from app.models import (
    BillingUser, DocumentType, Item, PaymentMethod, Receivable, Salesman, ThirdParty, ThirdPartyBranch, User, Warehouse,
)
from app.schemas.catalog import (
    BillingUserOut,
    BranchOut,
    DocumentTypeOut,
    PriceListOption,
    WarehouseOut,
    ItemOut,
    PaymentMethodOut,
    ReceivablesSummary,
    SalesmanOut,
    ThirdPartyOut,
)
from app.security import get_current_user, get_db
from app.services.order_service import credit_status, item_price, order_price_list, resolve_doc_type

router = APIRouter(tags=["catalogs"], dependencies=[Depends(get_current_user)])


def _like(value: str) -> str:
    escaped = value.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _search_items(stmt, search: str | None):
    """Filtra por código o nombre: primero el código exacto, luego los que empiezan así y luego el resto."""
    if not search or not search.strip():
        return stmt.order_by(Item.name, Item.id)
    pattern = _like(search)
    rank = case((func.lower(Item.code) == search.strip().lower(), 0),
                (Item.code.ilike(pattern[1:], escape="\\"), 1), else_=2)
    return stmt.where(or_(Item.code.ilike(pattern, escape="\\"), Item.name.ilike(pattern, escape="\\"))
                      ).order_by(rank, Item.name, Item.id)


def _has_stock():
    """Servicios, o ítems de inventario con existencias en al menos una bodega (o en total, si el
    migrador todavía no envía el detalle por bodega)."""
    by_wh = func.json_typeof(Item.stock_by_warehouse) == "object"
    # json_each_text falla si el JSON no es un objeto (p. ej. null)
    whs = func.json_each_text(case((by_wh, Item.stock_by_warehouse), else_=None)).table_valued("key", "value")
    some_wh = select(1).select_from(whs).where(cast(whs.c.value, Numeric) > 0).correlate(Item).exists()
    return or_(Item.is_inventory.is_(False), case((by_wh, some_wh), else_=Item.stock > 0))


@router.get("/items", response_model=list[ItemOut])
def list_items(
    search: str | None = Query(None, max_length=100),
    active_only: bool = True,
    in_stock: bool = Query(False, description="Solo servicios e ítems con existencias en alguna bodega"),
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    stmt = _search_items(select(Item), search).limit(limit)
    if active_only:
        stmt = stmt.where(Item.is_active.is_(True))
    if in_stock:
        stmt = stmt.where(_has_stock())
    return db.scalars(stmt).all()


@router.get("/third-parties", response_model=list[ThirdPartyOut])
def list_third_parties(
    search: str | None = Query(None, max_length=100),
    active_only: bool = True,
    mine: bool = Query(False, description="Solo los clientes del vendedor del usuario (pedidos)"),
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stmt = select(ThirdParty).order_by(ThirdParty.name).limit(limit)
    # TERCEROS_VENDEDOR de la app PHP: el vendedor solo ve sus clientes
    if mine and user.own_customers_only and not user.is_admin:
        stmt = stmt.where(ThirdParty.salesman_code == user.salesman_code)
    if active_only:
        stmt = stmt.where(ThirdParty.is_active.is_(True))
    if search:
        pattern = _like(search)
        stmt = stmt.where(
            or_(
                ThirdParty.identification.ilike(pattern, escape="\\"),
                ThirdParty.name.ilike(pattern, escape="\\"),
            )
        )
    return db.scalars(stmt).all()


@router.get("/payment-methods", response_model=list[PaymentMethodOut])
def list_payment_methods(
    active_only: bool = True,
    kind: str | None = Query(None, pattern="^(cash|credit)$"),
    db: Session = Depends(get_db),
):
    stmt = select(PaymentMethod).order_by(PaymentMethod.name)
    if active_only:
        stmt = stmt.where(PaymentMethod.is_active.is_(True))
    if kind:
        stmt = stmt.where(PaymentMethod.kind == kind)
    return db.scalars(stmt).all()


def _third_party_or_404(db: Session, third_party_id: int) -> ThirdParty:
    tp = db.get(ThirdParty, third_party_id)
    if tp is None:
        raise HTTPException(status_code=404, detail="Tercero no encontrado")
    return tp


@router.get("/third-parties/{third_party_id}/branches", response_model=list[BranchOut])
def third_party_branches(third_party_id: int, db: Session = Depends(get_db)):
    """Direcciones de envío del cliente (SHIPTO). Si no hay ninguna se usa la principal (0)."""
    tp = _third_party_or_404(db, third_party_id)
    rows = db.scalars(select(ThirdPartyBranch).where(ThirdPartyBranch.third_party_id == tp.id,
                                                     ThirdPartyBranch.is_active.is_(True))
                      .order_by(ThirdPartyBranch.code)).all()
    if not any(b.code == 0 for b in rows):
        rows = [ThirdPartyBranch(code=0, name="Principal", address=tp.address, phone=tp.phone), *rows]
    return rows


@router.get("/third-parties/{third_party_id}/receivables", response_model=ReceivablesSummary)
def third_party_receivables(third_party_id: int, db: Session = Depends(get_db)):
    """Cartera del cliente en SAI (documentos con saldo)."""
    tp = _third_party_or_404(db, third_party_id)
    rows = db.scalars(select(Receivable).where(Receivable.third_party_id == tp.id)
                      .order_by(Receivable.due_date, Receivable.doc_number)).all()
    today = date.today()
    overdue = [r for r in rows if r.due_date and r.due_date < today and r.balance > 0]
    updated = db.scalar(select(func.max(Receivable.updated_at)))
    limit, _, blocked = credit_status(db, tp)
    return ReceivablesSummary(
        credit_limit=limit,
        credit_blocked=blocked,
        items=rows,
        total=sum((r.balance for r in rows), Decimal(0)),
        overdue=sum((r.balance for r in overdue), Decimal(0)),
        overdue_count=len(overdue),
        updated_at=updated.isoformat() if updated else None,
    )


@router.get("/order-items", response_model=list[ItemOut])
def list_order_items(
    third_party_id: int,
    search: str | None = Query(None, max_length=100),
    limit: int = Query(30, ge=1, le=200),
    price_list: str | None = Query(None, max_length=10, description="Lista elegida; vacío = la del usuario / cliente"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Ítems para pedidos con el precio de la lista elegida o la que le corresponde al usuario / cliente."""
    tp = _third_party_or_404(db, third_party_id)
    code = order_price_list(price_list, user, tp)
    stmt = _search_items(select(Item).where(Item.is_active.is_(True)), search).limit(limit)
    out = []
    for item in db.scalars(stmt):
        data = ItemOut.model_validate(item)
        out.append(data.model_copy(update={"unit_price": item_price(item, code)}))
    return out


@router.get("/document-types", response_model=list[DocumentTypeOut])
def list_document_types(kind: str = Query(..., pattern="^(invoice|order)$"), db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    """Tipos de SAI para elegir en el formulario: TIPO = 'FA' (invoice) o 'PE' (order).
    El por defecto es el de la configuración de la empresa (o el que marca el migrador)."""
    types = db.scalars(select(DocumentType).where(DocumentType.kind == kind, DocumentType.is_active.is_(True))
                       .order_by(DocumentType.code)).all()
    default = resolve_doc_type(db, None, kind, user)
    out = [DocumentTypeOut(code=t.code, name=t.name, kind=t.kind, is_default=t.code == default) for t in types]
    return sorted(out, key=lambda t: not t.is_default)


@router.get("/warehouses", response_model=list[WarehouseOut])
def list_warehouses(db: Session = Depends(get_db)):
    return db.scalars(select(Warehouse).where(Warehouse.is_active.is_(True)).order_by(Warehouse.code)).all()


@router.get("/price-lists", response_model=list[PriceListOption])
def list_price_lists(db: Session = Depends(get_db)):
    """Listas de precios que traen los ítems de SAI (PRICE, PRICE1, ...)."""
    names: dict[str, str] = {}
    for lists in db.scalars(select(Item.price_lists).where(Item.is_active.is_(True)).limit(500)):
        for pl in lists or []:
            code = str(pl.get("code") or "").strip().upper()
            if code and code not in names:
                names[code] = str(pl.get("name") or code)
    return [PriceListOption(code=c, name=names[c]) for c in sorted(names, key=lambda c: (len(c), c))]


@router.get("/salesmen", response_model=list[SalesmanOut])
def list_salesmen(db: Session = Depends(get_db)):
    return db.scalars(select(Salesman).order_by(Salesman.name)).all()


@router.get("/billing-users", response_model=list[BillingUserOut])
def list_billing_users(db: Session = Depends(get_db)):
    """Usuarios de facturación de SAI (FATIPDOC) para asociar a los usuarios web."""
    return db.scalars(select(BillingUser).where(BillingUser.is_active.is_(True)).order_by(BillingUser.code)).all()
