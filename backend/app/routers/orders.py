from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import (
    InvoiceHeader,
    MigrationStatus,
    OrderAudit,
    OrderHeader,
    OrderStatus,
    ThirdParty,
    ThirdPartyBranch,
    User,
)
from app.routers.catalogs import _like
from app.schemas.order import OrderAuditOut, OrderIn, OrderOut, OrderPage, OrderSummary
from app.security import get_current_user, get_db
from app.services import order_service

router = APIRouter(prefix="/orders", tags=["orders"], dependencies=[Depends(get_current_user)])


def _visible(user: User) -> list:
    """Un usuario que solo maneja sus clientes ve solo sus pedidos."""
    if user.own_customers_only and not user.is_admin:
        return [OrderHeader.created_by_id == user.id]
    return []


def _get_or_404(db: Session, order_id: int, user: User) -> OrderHeader:
    order = db.get(OrderHeader, order_id)
    if order is None or (_visible(user) and order.created_by_id != user.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pedido no encontrado")
    return order


def _out(db: Session, order: OrderHeader) -> OrderOut:
    out = OrderOut.model_validate(order)
    branch = db.scalar(select(ThirdPartyBranch).where(ThirdPartyBranch.third_party_id == order.third_party_id,
                                                      ThirdPartyBranch.code == order.branch_code))
    invoices = db.scalars(select(InvoiceHeader).where(InvoiceHeader.order_id == order.id).order_by(InvoiceHeader.id)).unique()
    return out.model_copy(update={
        "branch": {"code": branch.code, "name": branch.name, "address": branch.address, "phone": branch.phone,
                   "city": branch.city} if branch else None,
        "invoices": [{"id": i.id, "number": i.number, "status": i.status, "total": float(i.total),
                      "migration_ref": i.migration_ref} for i in invoices],
    })


def _filters(search, third_party_id, date_from, date_to, user, doc_type=None) -> list:
    filters = _visible(user)
    if doc_type:  # tipo de pedido elegido en el listado (los que no tienen tipo guardado se muestran siempre)
        filters.append(or_(OrderHeader.doc_type == doc_type.strip(), OrderHeader.doc_type.is_(None)))
    if search:
        pattern = _like(search)
        filters.append(or_(OrderHeader.number.ilike(pattern, escape="\\"),
                           OrderHeader.migration_ref.ilike(pattern, escape="\\"),
                           ThirdParty.name.ilike(pattern, escape="\\"),
                           ThirdParty.identification.ilike(pattern, escape="\\")))
    if third_party_id:
        filters.append(OrderHeader.third_party_id == third_party_id)
    if date_from:
        filters.append(OrderHeader.order_date >= date_from)
    if date_to:
        filters.append(OrderHeader.order_date <= date_to)
    return filters


@router.get("", response_model=OrderPage)
def list_orders(
    search: str | None = Query(None, max_length=100),
    doc_type: str | None = Query(None, max_length=5),
    status_: OrderStatus | None = Query(None, alias="status"),
    third_party_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    filters = _filters(search, third_party_id, date_from, date_to, user, doc_type)
    if status_:
        filters.append(OrderHeader.status == status_.value)
    base = select(OrderHeader.id).join(ThirdParty, OrderHeader.third_party_id == ThirdParty.id).where(*filters)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    ids = db.scalars(base.order_by(OrderHeader.id.desc()).offset(skip).limit(limit)).all()
    items = db.scalars(select(OrderHeader).where(OrderHeader.id.in_(ids)).order_by(OrderHeader.id.desc())).unique().all() if ids else []
    return OrderPage(items=items, total=total or 0)


@router.get("/summary", response_model=OrderSummary)
def orders_summary(
    search: str | None = Query(None, max_length=100),
    doc_type: str | None = Query(None, max_length=5),
    third_party_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    filters = _filters(search, third_party_id, date_from, date_to, user, doc_type)
    rows = db.execute(
        select(OrderHeader.status, OrderHeader.migration_status, func.count(OrderHeader.id),
               func.coalesce(func.sum(OrderHeader.total), 0))
        .join(ThirdParty, OrderHeader.third_party_id == ThirdParty.id).where(*filters)
        .group_by(OrderHeader.status, OrderHeader.migration_status)
    ).all()
    by_status = {s.value: 0 for s in OrderStatus}
    by_sync = {s.value: 0 for s in MigrationStatus}
    amount = Decimal(0)
    for st, sync, count, total in rows:
        by_status[st] = by_status.get(st, 0) + count
        if st != OrderStatus.CANCELLED.value:
            amount += total
            by_sync[sync] = by_sync.get(sync, 0) + count
    today_amount, today_count = db.execute(
        select(func.coalesce(func.sum(OrderHeader.total), 0), func.count(OrderHeader.id)).where(
            OrderHeader.created_by_id == user.id, OrderHeader.order_date == date.today(),
            OrderHeader.status != OrderStatus.CANCELLED.value,
            *([or_(OrderHeader.doc_type == doc_type.strip(), OrderHeader.doc_type.is_(None))] if doc_type else []))
    ).one()
    return OrderSummary(count=sum(by_status.values()), amount=amount, today_amount=today_amount,
                        today_count=today_count, by_status=by_status, by_sync=by_sync)


@router.get("/invoiceable", response_model=list[OrderOut])
def invoiceable_orders(third_party_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Pedidos del cliente que se pueden cargar en una factura: ya en SAI y con cantidades pendientes."""
    orders = db.scalars(
        select(OrderHeader).where(
            OrderHeader.third_party_id == third_party_id,
            OrderHeader.migration_status == MigrationStatus.MIGRATED.value,
            OrderHeader.status.in_([OrderStatus.OPEN.value, OrderStatus.PARTIAL.value]),
        ).order_by(OrderHeader.id.desc())
    ).unique().all()
    return [_out(db, o) for o in orders]


@router.get("/{order_id}", response_model=OrderOut)
def get_order(order_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _out(db, _get_or_404(db, order_id, user))


@router.get("/{order_id}/audit", response_model=list[OrderAuditOut])
def order_audit(order_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _get_or_404(db, order_id, user)
    return db.scalars(select(OrderAudit).where(OrderAudit.order_id == order_id).order_by(OrderAudit.id.desc())).all()


@router.post("", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def create_order(data: OrderIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _out(db, order_service.create_order(db, data, user))


@router.put("/{order_id}", response_model=OrderOut)
def update_order(order_id: int, data: OrderIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _get_or_404(db, order_id, user)
    return _out(db, order_service.update_order(db, order_id, data, user))


@router.post("/{order_id}/cancel", response_model=OrderOut)
def cancel_order(order_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _get_or_404(db, order_id, user)
    return _out(db, order_service.cancel_order(db, order_id, user))

