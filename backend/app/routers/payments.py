from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Payment
from app.schemas.payment import PaymentPage
from app.security import get_current_user, get_db

router = APIRouter(prefix="/payments", tags=["payments"], dependencies=[Depends(get_current_user)])


@router.get("", response_model=PaymentPage)
def list_payments(
    payment_method_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    include_voided: bool = False,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=200),
    db: Session = Depends(get_db),
):
    filters = []
    if payment_method_id:
        filters.append(Payment.payment_method_id == payment_method_id)
    if date_from:
        filters.append(Payment.payment_date >= date_from)
    if date_to:
        filters.append(Payment.payment_date <= date_to)
    if not include_voided:
        filters.append(Payment.is_voided.is_(False))

    total = db.scalar(select(func.count(Payment.id)).where(*filters))
    amount_total = db.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(*filters, Payment.is_voided.is_(False))
    )
    items = db.scalars(select(Payment).where(*filters).order_by(Payment.id.desc()).offset(skip).limit(limit)).all()
    return PaymentPage(items=items, total=total or 0, amount_total=amount_total)
