from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import InvoiceHeader, InvoiceStatus, Payment, ThirdParty, User
from app.routers.catalogs import _like
from app.schemas.invoice import InvoiceIn, InvoiceOut, InvoicePage, InvoiceSummary
from app.schemas.payment import PaymentOut
from app.security import get_current_user, get_db
from app.services import invoice_service

router = APIRouter(prefix="/invoices", tags=["invoices"], dependencies=[Depends(get_current_user)])


def _get_or_404(db: Session, invoice_id: int) -> InvoiceHeader:
    invoice = db.get(InvoiceHeader, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Factura no encontrada")
    return invoice


def _common_filters(search, third_party_id, date_from, date_to, doc_type=None) -> list:
    filters = []
    if doc_type:  # tipo de factura elegido en el listado (las que no tienen tipo guardado se muestran siempre)
        filters.append(or_(InvoiceHeader.doc_type == doc_type.strip(), InvoiceHeader.doc_type.is_(None)))
    if search:
        pattern = _like(search)
        filters.append(
            or_(
                InvoiceHeader.number.ilike(pattern, escape="\\"),
                ThirdParty.name.ilike(pattern, escape="\\"),
                ThirdParty.identification.ilike(pattern, escape="\\"),
            )
        )
    if third_party_id:
        filters.append(InvoiceHeader.third_party_id == third_party_id)
    if date_from:
        filters.append(InvoiceHeader.issue_date >= date_from)
    if date_to:
        filters.append(InvoiceHeader.issue_date <= date_to)
    return filters


@router.get("", response_model=InvoicePage)
def list_invoices(
    search: str | None = Query(None, max_length=100, description="Número, nombre o identificación del tercero"),
    doc_type: str | None = Query(None, max_length=5),
    status_: InvoiceStatus | None = Query(None, alias="status"),
    third_party_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=200),
    db: Session = Depends(get_db),
):
    filters = _common_filters(search, third_party_id, date_from, date_to, doc_type)
    if status_:
        filters.append(InvoiceHeader.status == status_.value)

    base = select(InvoiceHeader.id).join(ThirdParty, InvoiceHeader.third_party_id == ThirdParty.id).where(*filters)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    ids = db.scalars(base.order_by(InvoiceHeader.id.desc()).offset(skip).limit(limit)).all()
    items = (
        db.scalars(select(InvoiceHeader).where(InvoiceHeader.id.in_(ids)).order_by(InvoiceHeader.id.desc()))
        .unique()
        .all()
        if ids
        else []
    )
    return InvoicePage(items=items, total=total or 0)


@router.get("/summary", response_model=InvoiceSummary)
def invoices_summary(
    search: str | None = Query(None, max_length=100),
    doc_type: str | None = Query(None, max_length=5),
    third_party_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
):
    """Totales para las tarjetas del listado (con los mismos filtros, sin el de estado)."""
    filters = _common_filters(search, third_party_id, date_from, date_to, doc_type)
    rows = db.execute(
        select(
            InvoiceHeader.status,
            func.count(InvoiceHeader.id),
            func.coalesce(func.sum(InvoiceHeader.total), 0),
            func.coalesce(func.sum(InvoiceHeader.paid_total), 0),
        )
        .join(ThirdParty, InvoiceHeader.third_party_id == ThirdParty.id)
        .where(*filters)
        .group_by(InvoiceHeader.status)
    ).all()

    by_status = {s.value: 0 for s in InvoiceStatus}
    billed = paid = Decimal(0)
    for st, count, total, paid_total in rows:
        by_status[st] = count
        if st != InvoiceStatus.CANCELLED.value:  # las anuladas no suman
            billed += total
            paid += paid_total
    return InvoiceSummary(
        count=sum(by_status.values()),
        billed=billed,
        paid=paid,
        balance=billed - paid,
        by_status=by_status,
    )


@router.get("/{invoice_id}", response_model=InvoiceOut)
def get_invoice(invoice_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, invoice_id)


@router.post("", response_model=InvoiceOut, status_code=status.HTTP_201_CREATED)
def create_invoice(data: InvoiceIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return invoice_service.create_invoice(db, data, user)


@router.put("/{invoice_id}", response_model=InvoiceOut)
def update_invoice(
    invoice_id: int, data: InvoiceIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    return invoice_service.update_invoice(db, invoice_id, data, user)


@router.post("/{invoice_id}/cancel", response_model=InvoiceOut)
def cancel_invoice(invoice_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return invoice_service.cancel_invoice(db, invoice_id, user)


@router.get("/{invoice_id}/payments", response_model=list[PaymentOut])
def list_invoice_payments(invoice_id: int, db: Session = Depends(get_db)):
    _get_or_404(db, invoice_id)
    return db.scalars(select(Payment).where(Payment.invoice_id == invoice_id).order_by(Payment.id)).all()
