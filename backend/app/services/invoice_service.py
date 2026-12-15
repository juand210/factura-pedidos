"""Reglas de negocio de facturas y pagos.

Los totales se calculan siempre en el servidor; lo que envía el frontend en
precios / cantidades se redondea y los impuestos se toman del ítem.
"""
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import (
    BillingUser,
    InvoiceDetail,
    InvoiceHeader,
    InvoiceStatus,
    Item,
    MigrationStatus,
    OrderDetail,
    OrderHeader,
    OrderStatus,
    Payment,
    Receivable,
    PaymentMethod,
    ThirdParty,
    User,
)
from app.schemas.invoice import InvoiceDetailIn, InvoiceIn
from app.schemas.payment import PaymentIn
from app.services import order_service

CENT = Decimal("0.01")
QTY = Decimal("0.0001")


def q2(value) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status_code=422, detail=detail)


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


# ── Facturas ──────────────────────────────────────────────────────────────────

def _validate_third_party(db: Session, third_party_id: int) -> None:
    tp = db.get(ThirdParty, third_party_id)
    if tp is None or not tp.is_active:
        raise _unprocessable("El tercero no existe o está inactivo")
    order_service.check_credit_limit(db, tp, "la factura")


def _fmt_qty(q: Decimal) -> str:
    return f"{Decimal(q).normalize():f}"


def _default_warehouse(db: Session, invoice: InvoiceHeader, user: User) -> str | None:
    """Bodega de las líneas que no la traen: la de la factura, la del usuario o la de su usuario de facturación."""
    if invoice.warehouse:
        return invoice.warehouse
    if user.warehouse:
        return user.warehouse
    if user.sai_user:
        return db.scalar(select(BillingUser.warehouse).where(BillingUser.code == user.sai_user))
    return None


def _check_stock(db: Session, details: list[InvoiceDetail], invoice_id: int | None = None,
                 default_wh: str | None = None) -> None:
    """Solo la factura mueve inventario (ITEMACT en SAI): no se factura más de lo disponible.

    Disponible = existencias de SAI en la bodega de la línea (SUM(ITEMACT.QTY) por LOCATION, las trae
    el migrador) menos lo facturado en la web en esa bodega que aún no está en SAI. Si el ítem todavía
    no tiene existencias por bodega se usa el total. Aplica a los ítems de inventario (TIPO 'I'),
    también a las líneas "para cambio", que igual salen de la bodega.
    """
    item_ids = {d.item_id for d in details}
    items = {i.id: i for i in db.scalars(select(Item).where(Item.id.in_(item_ids), Item.is_inventory.is_(True)))}
    if not items:
        return

    def key(item_id, wh):
        item = items[item_id]
        wh = (wh or default_wh or "").strip() or None
        return (item_id, wh if item.stock_by_warehouse is not None and wh else None)

    wanted: dict[tuple, Decimal] = {}
    for d in details:
        if d.item_id in items:
            k = key(d.item_id, d.warehouse)
            wanted[k] = wanted.get(k, Decimal(0)) + Decimal(d.quantity)

    filters = [
        InvoiceDetail.item_id.in_(items),
        InvoiceHeader.status != InvoiceStatus.CANCELLED.value,
        InvoiceHeader.migration_status != MigrationStatus.MIGRATED.value,
    ]
    if invoice_id is not None:
        filters.append(InvoiceHeader.id != invoice_id)
    pending: dict[tuple, Decimal] = {}
    for item_id, wh, qty in db.execute(
        select(InvoiceDetail.item_id, func.coalesce(InvoiceDetail.warehouse, InvoiceHeader.warehouse),
               func.coalesce(func.sum(InvoiceDetail.quantity), 0))
        .join(InvoiceHeader, InvoiceHeader.id == InvoiceDetail.invoice_id)
        .where(*filters).group_by(InvoiceDetail.item_id, func.coalesce(InvoiceDetail.warehouse, InvoiceHeader.warehouse))
    ).all():
        k = key(item_id, wh)
        pending[k] = pending.get(k, Decimal(0)) + Decimal(qty)

    faltan = []
    for (item_id, wh), qty in wanted.items():
        item = items[item_id]
        stock = item.stock if wh is None else (item.stock_by_warehouse or {}).get(wh, 0)
        available = Decimal(str(stock or 0)) - pending.get((item_id, wh), Decimal(0))
        if qty > available:
            bodega = f" en la bodega {wh}" if wh else ""
            faltan.append(f"{item.code} · {item.name}{bodega} (disponible {_fmt_qty(max(available, Decimal(0)))}, "
                          f"a facturar {_fmt_qty(qty)})")
    if faltan:
        raise _unprocessable("No es posible facturar por existencias del producto " + "; ".join(faltan))


def _build_details(db: Session, details_in: list[InvoiceDetailIn]) -> list[InvoiceDetail]:
    item_ids = {d.item_id for d in details_in}
    items = {i.id: i for i in db.scalars(select(Item).where(Item.id.in_(item_ids)))}

    details = []
    for line, d in enumerate(details_in, start=1):
        item = items.get(d.item_id)
        if item is None or not item.is_active:
            raise _unprocessable(f"Línea {line}: el ítem no existe o está inactivo")

        quantity = Decimal(d.quantity).quantize(QTY, rounding=ROUND_HALF_UP)
        unit_price = q2(d.unit_price)  # digitado; la web propone el precio de venta del ítem
        discount_rate = q2(d.discount_rate)
        tax_rate = q2(item.tax_rate or 0)

        subtotal = q2(quantity * unit_price)
        discount_amount = q2(subtotal * discount_rate / 100)
        tax_amount = q2((subtotal - discount_amount) * tax_rate / 100)
        bonus_value = Decimal(0)
        if d.is_bonus:
            # "Para cambio": se entrega sin cobro; el valor queda como referencia (TOTALBONO en SAI)
            bonus_value = subtotal - discount_amount
            unit_price = subtotal = discount_amount = tax_amount = Decimal(0)

        details.append(
            InvoiceDetail(
                line=line,
                item_id=item.id,
                price_list=(d.price_list or "").strip().upper() or None,
                warehouse=order_service.resolve_warehouse(db, d.warehouse) if item.is_inventory else None,  # solo inventario
                description=item.name,  # la del ítem en SAI: no se modifica desde la web
                quantity=quantity,
                unit_price=unit_price,
                discount_rate=discount_rate,
                tax_rate=tax_rate,
                subtotal=subtotal,
                discount_amount=discount_amount,
                tax_amount=tax_amount,
                total=subtotal - discount_amount + tax_amount,
                order_detail_id=d.order_detail_id,
                is_bonus=d.is_bonus,
                bonus_value=bonus_value,
            )
        )
    return details


def _apply_totals(invoice: InvoiceHeader) -> None:
    invoice.subtotal = sum((d.subtotal for d in invoice.details), Decimal(0))
    invoice.discount_total = sum((d.discount_amount for d in invoice.details), Decimal(0))
    invoice.tax_total = sum((d.tax_amount for d in invoice.details), Decimal(0))
    invoice.total = sum((d.total for d in invoice.details), Decimal(0))


def _refresh_payment_status(db: Session, invoice: InvoiceHeader) -> None:
    paid = q2(db.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.invoice_id == invoice.id, Payment.is_voided.is_(False)
        )
    ))
    # Lo pagado en SAI (total - saldo en cartera): cuenta también lo recaudado allá con recibos de caja.
    # Se toma el mayor para no contar dos veces lo que se pagó en la web y ya está en SAI.
    if invoice.sai_balance is not None:
        sai_paid = min(max(Decimal(invoice.total) - Decimal(invoice.sai_balance), Decimal(0)), Decimal(invoice.total))
        paid = max(paid, q2(sai_paid))
    invoice.paid_total = paid
    if invoice.status == InvoiceStatus.CANCELLED.value:
        return
    if invoice.paid_total <= 0:
        invoice.status = InvoiceStatus.OPEN.value
    elif invoice.paid_total >= invoice.total:
        invoice.status = InvoiceStatus.PAID.value
    else:
        invoice.status = InvoiceStatus.PARTIAL.value


def apply_sai_balances(db: Session, as_of=None) -> int:
    """Con la cartera de SAI completa (tabla receivables) actualiza el saldo de las facturas que ya
    están en SAI: migration_ref = "F1-56" se busca como CARPRO CRUCE 'F1', INVC 56. Si no aparece en
    la cartera su saldo es 0 (pagada). Retorna cuántas facturas cambiaron de saldo."""
    saldos: dict[tuple, Decimal] = {}
    for tp_id, tipo, num, bal in db.execute(
        select(Receivable.third_party_id, Receivable.doc_type, Receivable.doc_number, func.sum(Receivable.balance))
        .group_by(Receivable.third_party_id, Receivable.doc_type, Receivable.doc_number)
    ).all():
        saldos[(tp_id, tipo.strip().upper(), num.strip().lstrip("0"))] = Decimal(bal)
    # Solo facturas migradas antes de la foto de la cartera: una migrada después aún no está en ella
    snapshot = as_of or db.scalar(select(func.max(Receivable.updated_at)))
    if snapshot is None:  # sin cartera recibida no se sabe nada de los saldos
        return 0
    filters = [
        InvoiceHeader.migration_status == MigrationStatus.MIGRATED.value,
        InvoiceHeader.status != InvoiceStatus.CANCELLED.value,
        InvoiceHeader.migration_ref.is_not(None),
    ]
    filters.append(or_(InvoiceHeader.migrated_at.is_(None), InvoiceHeader.migrated_at <= snapshot))
    changed = 0
    for inv in db.scalars(select(InvoiceHeader).where(*filters)):
        tipo, _, num = inv.migration_ref.rpartition("-")
        if not tipo or not num:
            continue
        bal = q2(max(saldos.get((inv.third_party_id, tipo.strip().upper(), num.strip().lstrip("0")), Decimal(0)), Decimal(0)))
        if inv.sai_balance is None or q2(inv.sai_balance) != bal:
            inv.sai_balance = bal
            _refresh_payment_status(db, inv)
            changed += 1
    return changed


def _get_invoice_for_update(db: Session, invoice_id: int) -> InvoiceHeader:
    # with_for_update bloquea la fila en PostgreSQL (SQLite lo ignora)
    invoice = db.scalars(
        select(InvoiceHeader).where(InvoiceHeader.id == invoice_id).with_for_update(of=InvoiceHeader)
    ).unique().first()
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Factura no encontrada")
    return invoice


def _ensure_not_migrated(invoice: InvoiceHeader, action: str) -> None:
    if invoice.migration_status == MigrationStatus.MIGRATED.value:
        ref = f" ({invoice.migration_ref})" if invoice.migration_ref else ""
        raise _conflict(f"La factura ya fue migrada a SAI{ref}: no se puede {action}")


# ── Pedidos que se facturan ───────────────────────────────────────────────────

def _release_order(db: Session, invoice: InvoiceHeader, user: User | None, reason: str) -> None:
    """Devuelve al pedido las cantidades de esta factura (al editarla o anularla)."""
    if not invoice.order_id:
        return
    order = order_service.get_order_for_update(db, invoice.order_id)
    lines = {d.id: d for d in order.details}
    released = []
    for det in invoice.details:
        od = lines.get(det.order_detail_id)
        if od is not None:
            od.invoiced_qty = max((od.invoiced_qty or Decimal(0)) - det.quantity, Decimal(0))
            released.append({"item": od.item.code, "quantity": float(det.quantity)})
    order_service.refresh_status(order)
    if released:
        order_service.audit(db, order, reason, user, {"invoice": invoice.number, "lines": released})


def _check_order(db: Session, data: InvoiceIn) -> OrderHeader | None:
    """El pedido debe ser del mismo cliente, estar YA en SAI y tener cantidades pendientes."""
    if not data.order_id:
        if any(d.order_detail_id for d in data.details):
            raise _unprocessable("Hay líneas de un pedido pero la factura no tiene pedido")
        return None
    order = order_service.get_order_for_update(db, data.order_id)
    if order.third_party_id != data.third_party_id:
        raise _unprocessable(f"El pedido {order.number} es de otro cliente")
    if order.status == OrderStatus.CANCELLED.value:
        raise _unprocessable(f"El pedido {order.number} está anulado")
    if order.migration_status != MigrationStatus.MIGRATED.value:
        raise _unprocessable(f"El pedido {order.number} aún no está sincronizado con SAI: espere a que el migrador lo pase")
    lines = {d.id: d for d in order.details}
    asked: dict[int, Decimal] = {}
    for n, d in enumerate(data.details, start=1):
        if d.order_detail_id is None:
            continue
        od = lines.get(d.order_detail_id)
        if od is None:
            raise _unprocessable(f"Línea {n}: no pertenece al pedido {order.number}")
        if od.item_id != d.item_id:
            raise _unprocessable(f"Línea {n}: el ítem no coincide con la línea del pedido")
        if od.is_bonus != d.is_bonus:
            raise _unprocessable(f"Línea {n}: la marca 'para cambio' debe ser la misma del pedido")
        asked[od.id] = asked.get(od.id, Decimal(0)) + Decimal(d.quantity)
    if not asked:
        raise _unprocessable(f"La factura no tiene líneas del pedido {order.number}")
    for od_id, qty in asked.items():
        od = lines[od_id]
        if qty > od.pending_qty:
            raise _unprocessable(f"{od.item.code}: la cantidad ({qty:g}) supera lo pendiente del pedido ({od.pending_qty:g})")
    return order


def _consume_order(db: Session, order: OrderHeader | None, invoice: InvoiceHeader, user: User) -> None:
    if order is None:
        return
    lines = {d.id: d for d in order.details}
    used = []
    for det in invoice.details:
        od = lines.get(det.order_detail_id)
        if od is not None:
            od.invoiced_qty = (od.invoiced_qty or Decimal(0)) + det.quantity
            used.append({"item": od.item.code, "quantity": float(det.quantity)})
    order_service.refresh_status(order)
    order_service.audit(db, order, "Facturación", user, {"invoice": invoice.number, "lines": used})


def create_invoice(db: Session, data: InvoiceIn, user: User) -> InvoiceHeader:
    _validate_third_party(db, data.third_party_id)
    order = _check_order(db, data)
    invoice = InvoiceHeader(
        third_party_id=data.third_party_id,
        issue_date=data.issue_date,
        due_date=data.due_date,
        notes=data.notes,
        created_by_id=user.id,
        status=InvoiceStatus.OPEN.value,
        paid_total=Decimal(0),
        order_id=order.id if order else None,
        # Lo fija el usuario de facturación de SAI del usuario web: no se elige en la factura
        doc_type=order_service.resolve_doc_type(db, None, "invoice", user),
        sai_user=user.sai_user,
        warehouse=order_service.resolve_warehouse(db, data.warehouse) or (order.warehouse if order else None) or user.warehouse,
    )
    invoice.details = _build_details(db, data.details)
    _check_stock(db, invoice.details, default_wh=_default_warehouse(db, invoice, user))
    _apply_totals(invoice)
    # Todo se valida antes del flush: una factura rechazada no consume número
    _validate_payment_plan(db, invoice, data)
    db.add(invoice)
    db.flush()
    invoice.number = order_service.next_web_number(db, InvoiceHeader, invoice.doc_type, "FV")
    _consume_order(db, order, invoice, user)
    _apply_initial_payments(db, invoice, data, user)
    db.commit()
    db.expire(invoice, ["payments"])
    return invoice


def update_invoice(db: Session, invoice_id: int, data: InvoiceIn, user: User) -> InvoiceHeader:
    invoice = _get_invoice_for_update(db, invoice_id)
    if invoice.status == InvoiceStatus.CANCELLED.value:
        raise _conflict("No se puede modificar una factura anulada")
    if invoice.paid_total and invoice.paid_total > 0:
        raise _conflict("No se puede modificar una factura con pagos registrados")
    _ensure_not_migrated(invoice, "modificar")

    _validate_third_party(db, data.third_party_id)
    _release_order(db, invoice, user, "Edición de factura")
    db.flush()
    order = _check_order(db, data)
    invoice.order_id = order.id if order else None
    invoice.third_party_id = data.third_party_id
    invoice.issue_date = data.issue_date
    invoice.due_date = data.due_date
    invoice.notes = data.notes
    # Conserva el tipo con que se creó (su número web lleva ese prefijo)
    invoice.doc_type = invoice.doc_type or order_service.resolve_doc_type(db, None, "invoice", user)
    invoice.sai_user = invoice.sai_user or user.sai_user
    invoice.warehouse = order_service.resolve_warehouse(db, data.warehouse) or (order.warehouse if order else None) or user.warehouse
    invoice.details.clear()
    db.flush()  # elimina las líneas anteriores antes de insertar las nuevas
    invoice.details.extend(_build_details(db, data.details))
    _check_stock(db, invoice.details, invoice.id, _default_warehouse(db, invoice, user))
    _apply_totals(invoice)
    _validate_payment_plan(db, invoice, data)
    db.flush()
    _consume_order(db, order, invoice, user)
    _apply_initial_payments(db, invoice, data, user)
    db.commit()
    db.expire(invoice, ["payments"])
    return invoice


def cancel_invoice(db: Session, invoice_id: int, user: User | None = None) -> InvoiceHeader:
    invoice = _get_invoice_for_update(db, invoice_id)
    if invoice.status == InvoiceStatus.CANCELLED.value:
        raise _conflict("La factura ya está anulada")
    _ensure_not_migrated(invoice, "anular")
    if invoice.paid_total and invoice.paid_total > 0:
        raise _conflict("Anule primero los pagos de la factura")
    _release_order(db, invoice, user, "Anulación de factura")
    invoice.status = InvoiceStatus.CANCELLED.value
    db.commit()
    return invoice


# ── Pagos ─────────────────────────────────────────────────────────────────────

def _apply_payment(db: Session, invoice: InvoiceHeader, data: PaymentIn, user: User) -> Payment:
    """Valida y agrega un pago a la factura, sin confirmar la transacción."""
    method = db.get(PaymentMethod, data.payment_method_id)
    if method is None or not method.is_active:
        raise _unprocessable("El método de pago no existe o está inactivo")
    if method.kind == "credit":
        raise _unprocessable(f"{method.name} es una forma de pago a crédito: no se registra como pago recibido")

    amount = q2(data.amount)
    if amount > invoice.balance:
        raise _unprocessable(f"El pago ({amount}) supera el saldo de la factura ({invoice.balance})")

    payment = Payment(
        invoice_id=invoice.id,
        payment_method_id=method.id,
        payment_date=data.payment_date,
        amount=amount,
        reference=data.reference,
        notes=data.notes,
        created_by_id=user.id,
    )
    db.add(payment)
    db.flush()
    _refresh_payment_status(db, invoice)
    return payment


def _validate_payment_plan(db: Session, invoice: InvoiceHeader, data: InvoiceIn) -> None:
    """Valida los pagos enviados con la factura y la forma de pago del saldo, y fija esta última.

    No escribe nada en la base: se llama antes de reservar el número de la factura.
    """
    for p in data.payments:
        method = db.get(PaymentMethod, p.payment_method_id)
        if method is None or not method.is_active:
            raise _unprocessable("El método de pago no existe o está inactivo")
        if method.kind == "credit":
            raise _unprocessable(f"{method.name} es una forma de pago a crédito: no se registra como pago recibido")
    paid = sum((q2(p.amount) for p in data.payments), Decimal(0))
    if paid > invoice.total:
        raise _unprocessable(f"Los pagos ({paid}) superan el total de la factura ({invoice.total})")

    invoice.credit_parts = None
    if data.credits:
        # Varias formas de pago con su valor: contado (pagos) + crédito deben sumar el total
        parts, seen = [], set()
        for c in data.credits:
            method = db.get(PaymentMethod, c.payment_method_id)
            if method is None or not method.is_active:
                raise _unprocessable("La forma de pago no existe o está inactiva")
            if method.kind != "credit":
                raise _unprocessable(f"{method.name} no es una forma de pago a crédito")
            if method.id in seen:
                raise _unprocessable(f"La forma de pago {method.name} está repetida")
            seen.add(method.id)
            parts.append((method, q2(c.amount)))
        total_parts = paid + sum((a for _, a in parts), Decimal(0))
        if total_parts != invoice.total:
            raise _unprocessable(f"Las formas de pago suman {total_parts} y la factura {invoice.total}: deben ser iguales")
        main = max(parts, key=lambda x: x[1])[0]
        invoice.credit_method_id = main.id
        invoice.credit_parts = [{"method_id": m.id, "code": m.code, "name": m.name, "days": m.days, "amount": str(a)}
                                for m, a in parts]
        days = max((m.days or 0) for m, _ in parts)
        if invoice.due_date is None and days:
            invoice.due_date = invoice.issue_date + timedelta(days=days)
        return

    if paid >= invoice.total and data.payments:
        invoice.credit_method_id = None
        return
    if not data.credit_method_id:
        raise _unprocessable("Seleccione la forma de pago de la factura")
    method = db.get(PaymentMethod, data.credit_method_id)
    if method is None or not method.is_active or method.kind != "credit":
        raise _unprocessable("La forma de pago del saldo debe ser una forma de pago a crédito activa")
    invoice.credit_method_id = method.id
    if invoice.due_date is None and method.days:
        invoice.due_date = invoice.issue_date + timedelta(days=method.days)


def _apply_initial_payments(db: Session, invoice: InvoiceHeader, data: InvoiceIn, user: User) -> None:
    """Graba los pagos enviados con la factura (ya validados por _validate_payment_plan)."""
    if not data.payments:
        invoice.paid_total = Decimal(0)
        invoice.status = InvoiceStatus.OPEN.value
        return
    for p in data.payments:
        _apply_payment(db, invoice, p, user)


# Los abonos y pagos de cartera se registran en SAI (recibos de caja): la web solo hace pedidos y
# facturas, y toma el saldo de cada factura de la cartera de SAI (apply_sai_balances).
