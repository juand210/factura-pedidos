"""Reglas de negocio de pedidos (tomadas de la app de pedidos PHP + SAI).

* El precio NO lo digita el vendedor: sale de una lista de precios del ítem. Por defecto la del
  usuario (PRICE..PRICE5 fija, o "C" = según el nivel del cliente: 1=PRICE, 2=PRICE1 ... 6=PRICE5);
  en el pedido se puede elegir otra. Un precio en 0 no se acepta.
* Tipo de pedido (TIPDOC con TIPO = 'PE') y bodega se pueden elegir; vacíos = los por defecto.
* Cantidad > 0, descuento entre 0 y 100 %, IVA del ítem.
* "Cambio" (bonificado): la línea no suma al total del pedido; su valor va en bonus_total.
* Si el usuario solo maneja sus clientes, el tercero debe ser de su vendedor.
* El pedido se puede editar o anular mientras no esté en SAI y no se haya facturado.
* Todo cambio queda en la bitácora (Creación / Modificación con Agregado-Modificado-Eliminado / Anulación).
"""
import re
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException, status
from sqlalchemy import Integer, func, select, text
from sqlalchemy.orm import Session

from app.models import (
    BillingUser,
    DocumentType,
    Item,
    MigrationStatus,
    OrderAudit,
    OrderDetail,
    OrderHeader,
    OrderStatus,
    PaymentMethod,
    Receivable,
    ThirdParty,
    ThirdPartyBranch,
    User,
    Warehouse,
)
from app.schemas.order import OrderIn

CENT = Decimal("0.01")
QTY = Decimal("0.0001")
# Nivel de precios del cliente (SAI) -> campo de precio del ítem
LEVEL_TO_LIST = {"1": "PRICE", "2": "PRICE1", "3": "PRICE2", "4": "PRICE3", "5": "PRICE4", "6": "PRICE5"}


def q2(value) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status_code=422, detail=detail)


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


# ── Precios ───────────────────────────────────────────────────────────────────

def level_list(third_party: ThirdParty | None) -> str | None:
    """Lista de precios según el nivel del cliente en SAI (CUST.NIVEL)."""
    level = (third_party.price_level or "").strip() if third_party else ""
    return LEVEL_TO_LIST.get(level, level.upper() if level.upper() in LEVEL_TO_LIST.values() else None)


def price_list_for(user: User, third_party: ThirdParty | None) -> str | None:
    """Código de la lista de precios que aplica (None = precio por defecto del ítem)."""
    code = (user.price_list or "").strip().upper()
    if code == "C":
        return level_list(third_party)
    return code or None


def order_price_list(data_list: str | None, user: User, third_party: ThirdParty | None) -> str | None:
    """Lista elegida en el formulario; si no, la del usuario / nivel del cliente."""
    code = (data_list or "").strip().upper()
    if code == "C":
        return level_list(third_party)
    return code or price_list_for(user, third_party)


def item_price(item: Item, list_code: str | None) -> Decimal:
    if list_code:
        for pl in item.price_lists or []:
            if str(pl.get("code", "")).upper() == list_code:
                return q2(pl.get("price") or 0)
    return q2(item.unit_price or 0)


def list_price(item: Item, list_code: str | None) -> Decimal:
    """Precio del ítem en esa lista; sin lista o si el ítem no la tiene, 0."""
    for pl in item.price_lists or [] if list_code else []:
        if str(pl.get("code", "")).upper() == list_code:
            return q2(pl.get("price") or 0)
    return Decimal(0)


# ── Validaciones ──────────────────────────────────────────────────────────────

KIND_NAME = {"invoice": "factura", "order": "pedido"}


def billing_user_for(db: Session, user: User | None) -> BillingUser | None:
    """Usuario de facturación de SAI (FATIPDOC) asociado al usuario web."""
    if user is None or not user.sai_user:
        return None
    return db.scalar(select(BillingUser).where(BillingUser.code == user.sai_user))


def resolve_doc_type(db: Session, code: str | None, kind: str, user: User | None = None) -> str | None:
    """Tipo de documento de SAI elegido (debe existir con ese TIPO). Vacío = el del usuario de
    facturación de SAI del usuario (FATIPDOC.PREFIJO / TIPO_PE), si no el de Configuración."""
    types = db.scalars(select(DocumentType).where(DocumentType.kind == kind, DocumentType.is_active.is_(True))).all()
    code = (code or "").strip()
    if code:
        match = next((t for t in types if t.code.upper() == code.upper()), None)
        if match is None:
            raise _unprocessable(f"El tipo de {KIND_NAME[kind]} {code} no existe en SAI")
        return match.code
    from app.services.settings_service import get_settings
    bu = billing_user_for(db, user)
    own = (bu.invoice_type if kind == "invoice" else bu.order_type) if bu else None
    s = get_settings(db)
    wanted = s.invoice_doc_type if kind == "invoice" else s.order_doc_type
    default = next((t for t in types if own and t.code.upper() == own.upper()), None) \
        or next((t for t in types if wanted and t.code.upper() == wanted.upper()), None) \
        or next((t for t in types if t.is_default), None)
    return default.code if default else None


def next_web_number(db: Session, model, doc_type: str | None, fallback: str) -> str:
    """Número web con el tipo de documento elegido: PE-000001, PE2-000001, F1-000001...
    (consecutivo propio por tipo). Sin tipo, el prefijo genérico (PW / FV)."""
    prefix = (doc_type or "").strip().upper() or fallback
    # Serializa la numeración del tipo en esta empresa (dos documentos a la vez no toman el mismo)
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"{model.__tablename__}:{prefix}"})
    last = db.scalar(
        select(func.max(func.cast(func.substr(model.number, len(prefix) + 2), Integer)))
        .where(model.number.op("~")(f"^{re.escape(prefix)}-[0-9]+$"))
    )
    return f"{prefix}-{(last or 0) + 1:06d}"


def resolve_warehouse(db: Session, code: str | None) -> str | None:
    """Bodega elegida: si el migrador ya cargó las bodegas de SAI, debe ser una de ellas."""
    code = (code or "").strip()
    if not code:
        return None
    known = db.scalars(select(Warehouse.code).where(Warehouse.is_active.is_(True))).all()
    if known:
        match = next((k for k in known if k.upper() == code.upper()), None)
        if match is None:
            raise _unprocessable(f"La bodega {code} no existe en SAI")
        return match
    return code


def check_customer(db: Session, user: User, third_party_id: int) -> ThirdParty:
    tp = db.get(ThirdParty, third_party_id)
    if tp is None or not tp.is_active:
        raise _unprocessable("El cliente no existe o está inactivo")
    if user.own_customers_only and not user.is_admin:
        if user.salesman_code is None or tp.salesman_code != user.salesman_code:
            raise _unprocessable("El cliente no está asignado a su vendedor")
    check_credit_limit(db, tp, "el pedido")
    return tp


def credit_status(db: Session, tp: ThirdParty) -> tuple[Decimal, Decimal, bool]:
    """(cupo, saldo de cartera en SAI, bloqueado). Cupo 0 = el cliente no tiene límite de crédito."""
    limit = Decimal(tp.credit_limit or 0)
    balance = db.scalar(select(func.coalesce(func.sum(Receivable.balance), 0))
                        .where(Receivable.third_party_id == tp.id)) or Decimal(0)
    balance = Decimal(balance)
    return limit, balance, limit > 0 and balance > limit


def _money(v: Decimal) -> str:
    return "$" + f"{Decimal(v):,.0f}".replace(",", ".")


def check_credit_limit(db: Session, tp: ThirdParty, doc: str) -> None:
    """Si el saldo de cartera del cliente supera su cupo de crédito (CUST.CREDITLMT) no se le vende."""
    limit, balance, blocked = credit_status(db, tp)
    if blocked:
        raise _unprocessable(f"No es posible hacer {doc}: el saldo de cartera del cliente ({_money(balance)}) "
                             f"supera su límite de crédito ({_money(limit)})")


def _check_branch(db: Session, tp: ThirdParty, code: int) -> None:
    if code == 0:
        return
    branch = db.scalar(select(ThirdPartyBranch).where(ThirdPartyBranch.third_party_id == tp.id,
                                                      ThirdPartyBranch.code == code))
    if branch is None or not branch.is_active:
        raise _unprocessable(f"La dirección de envío {code} no existe para el cliente")


def _payment_method(db: Session, tp: ThirdParty, method_id: int | None) -> int:
    """Forma de pago del pedido (obligatoria): la elegida o, si no se envía, la del cliente en SAI."""
    if method_id:
        method = db.get(PaymentMethod, method_id)
        if method is None or not method.is_active:
            raise _unprocessable("La forma de pago no existe o está inactiva")
        return method.id
    found = None
    if tp.payment_method_code:  # la forma de pago del cliente en SAI
        found = db.scalar(select(PaymentMethod.id).where(PaymentMethod.code == tp.payment_method_code,
                                                         PaymentMethod.is_active.is_(True)))
    if found is None:
        raise _unprocessable("Seleccione la forma de pago del pedido")
    return found


def _build_details(db: Session, data: OrderIn, tp: ThirdParty, user: User) -> list[OrderDetail]:
    items = {i.id: i for i in db.scalars(select(Item).where(Item.id.in_({d.item_id for d in data.details})))}
    list_code = order_price_list(data.price_list, user, tp)
    details = []
    for line, d in enumerate(data.details, start=1):
        item = items.get(d.item_id)
        if item is None or not item.is_active:
            raise _unprocessable(f"Línea {line}: el ítem no existe o está inactivo")
        line_list = order_price_list(d.price_list, user, tp) if d.price_list else list_code
        # Precio digitado en la línea; si no, el de su lista de precios (sin lista o sin precio en ella, 0)
        price = q2(d.unit_price) if d.unit_price is not None and d.unit_price > 0 else list_price(item, line_list)
        if price <= 0:
            if not line_list:
                raise _unprocessable(f"Línea {line}: escriba el precio o elija la lista de precios del ítem {item.code} (precio 0)")
            raise _unprocessable(f"Línea {line}: el ítem {item.code} tiene precio 0 en la lista {line_list}; elija otra")
        quantity = Decimal(d.quantity).quantize(QTY, rounding=ROUND_HALF_UP)
        discount_rate = q2(d.discount_rate)
        tax_rate = q2(item.tax_rate or 0)
        subtotal = q2(quantity * price)
        discount_amount = q2(subtotal * discount_rate / 100)
        tax_amount = q2((subtotal - discount_amount) * tax_rate / 100)
        details.append(OrderDetail(
            line=line, item_id=item.id, description=item.name, price_list=line_list,
            warehouse=resolve_warehouse(db, d.warehouse) if item.is_inventory else None,  # solo ítems de inventario
            notes=(d.notes or "").strip() or None, is_bonus=d.is_bonus,
            quantity=quantity, unit_price=price, discount_rate=discount_rate, tax_rate=tax_rate,
            subtotal=subtotal, discount_amount=discount_amount, tax_amount=tax_amount,
            total=subtotal - discount_amount + tax_amount, invoiced_qty=Decimal(0),
        ))
    return details


def _apply_totals(order: OrderHeader) -> None:
    charged = [d for d in order.details if not d.is_bonus]
    order.subtotal = sum((d.subtotal for d in charged), Decimal(0))
    order.discount_total = sum((d.discount_amount for d in charged), Decimal(0))
    order.tax_total = sum((d.tax_amount for d in charged), Decimal(0))
    order.total = sum((d.total for d in charged), Decimal(0))
    order.bonus_total = sum((d.subtotal - d.discount_amount for d in order.details if d.is_bonus), Decimal(0))


# ── Bitácora ──────────────────────────────────────────────────────────────────

def _line_snapshot(d: OrderDetail) -> dict:
    return {"item": d.item.code if d.item else str(d.item_id), "description": d.description,
            "quantity": float(d.quantity), "unit_price": float(d.unit_price), "discount_rate": float(d.discount_rate),
            "is_bonus": d.is_bonus, "notes": d.notes, "total": float(d.total)}


def _header_snapshot(o: OrderHeader) -> dict:
    return {"branch_code": o.branch_code, "delivery_date": o.delivery_date.isoformat() if o.delivery_date else None,
            "notes": o.notes, "customer_po": o.customer_po, "payment_method_id": o.payment_method_id,
            "subtotal": float(o.subtotal or 0), "tax_total": float(o.tax_total or 0),
            "discount_total": float(o.discount_total or 0), "total": float(o.total or 0),
            "bonus_total": float(o.bonus_total or 0), "doc_type": o.doc_type, "warehouse": o.warehouse}


def audit(db: Session, order: OrderHeader, operation: str, user: User | None, changes: dict | None = None) -> None:
    db.add(OrderAudit(order_id=order.id, operation=operation, username=user.username if user else "migrador",
                      changes=changes or {}))


def _diff_lines(old: list[dict], new: list[dict]) -> list[dict]:
    """Agregado / Modificado / Eliminado por ítem (como auditoria_pedidod)."""
    def key(x):
        return (x["item"], x["is_bonus"])
    old_map, new_map = {}, {}
    for x in old:
        old_map.setdefault(key(x), []).append(x)
    for x in new:
        new_map.setdefault(key(x), []).append(x)
    out = []
    for k in list(dict.fromkeys([*old_map, *new_map])):
        o, n = old_map.get(k, []), new_map.get(k, [])
        for i in range(max(len(o), len(n))):
            a, b = (o[i] if i < len(o) else None), (n[i] if i < len(n) else None)
            if a is None:
                out.append({"op": "Agregado", **b})
            elif b is None:
                out.append({"op": "Eliminado", **a})
            elif any(a[f] != b[f] for f in ("quantity", "discount_rate", "notes", "unit_price")):
                out.append({"op": "Modificado", **b, "before": {f: a[f] for f in ("quantity", "discount_rate", "notes", "unit_price")}})
    return out


# ── Pedidos ───────────────────────────────────────────────────────────────────

def get_order_for_update(db: Session, order_id: int) -> OrderHeader:
    order = db.scalars(
        select(OrderHeader).where(OrderHeader.id == order_id).with_for_update(of=OrderHeader)
    ).unique().first()
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pedido no encontrado")
    return order


def _ensure_editable(order: OrderHeader, action: str) -> None:
    if order.status == OrderStatus.CANCELLED.value:
        raise _conflict(f"El pedido está anulado: no se puede {action}")
    if order.migration_status == MigrationStatus.MIGRATED.value:
        raise _conflict(f"El pedido ya está en SAI ({order.migration_ref}): no se puede {action}")
    if any((d.invoiced_qty or 0) > 0 for d in order.details):
        raise _conflict(f"El pedido ya tiene facturas: no se puede {action}")


def create_order(db: Session, data: OrderIn, user: User) -> OrderHeader:
    tp = check_customer(db, user, data.third_party_id)
    _check_branch(db, tp, data.branch_code)
    order = OrderHeader(
        third_party_id=tp.id, branch_code=data.branch_code, order_date=data.order_date,
        delivery_date=data.delivery_date, notes=(data.notes or "").strip() or None,
        customer_po=(data.customer_po or "").strip() or None,
        payment_method_id=_payment_method(db, tp, data.payment_method_id),
        salesman_code=user.salesman_code if user.salesman_code is not None else tp.salesman_code,
        warehouse=resolve_warehouse(db, data.warehouse) or user.warehouse,
        doc_type=resolve_doc_type(db, data.doc_type, "order", user),
        sai_user=user.sai_user,
        created_by_id=user.id, status=OrderStatus.OPEN.value,
    )
    order.details = _build_details(db, data, tp, user)
    _apply_totals(order)
    db.add(order)
    db.flush()
    order.number = next_web_number(db, OrderHeader, order.doc_type, "PW")
    db.flush()
    audit(db, order, "Creación", user, {"header": _header_snapshot(order),
                                         "lines": [{"op": "Agregado", **_line_snapshot(d)} for d in order.details]})
    db.commit()
    return order


def update_order(db: Session, order_id: int, data: OrderIn, user: User) -> OrderHeader:
    order = get_order_for_update(db, order_id)
    _ensure_editable(order, "modificar")
    if data.third_party_id != order.third_party_id:
        raise _unprocessable("No se puede cambiar el cliente de un pedido: anúlelo y cree uno nuevo")
    tp = check_customer(db, user, data.third_party_id)
    _check_branch(db, tp, data.branch_code)
    before_header, before_lines = _header_snapshot(order), [_line_snapshot(d) for d in order.details]

    order.branch_code = data.branch_code
    order.order_date = data.order_date
    order.delivery_date = data.delivery_date
    order.notes = (data.notes or "").strip() or None
    order.customer_po = (data.customer_po or "").strip() or None
    order.payment_method_id = _payment_method(db, tp, data.payment_method_id)
    order.doc_type = resolve_doc_type(db, data.doc_type, "order", user)
    order.sai_user = order.sai_user or user.sai_user
    order.warehouse = resolve_warehouse(db, data.warehouse) or user.warehouse
    order.details.clear()
    db.flush()
    order.details.extend(_build_details(db, data, tp, user))
    _apply_totals(order)
    # Si estaba con error de sincronización, se vuelve a intentar con los datos nuevos
    if order.migration_status == MigrationStatus.ERROR.value:
        order.migration_status = MigrationStatus.PENDING.value
    db.flush()
    after_header = _header_snapshot(order)
    lines = _diff_lines(before_lines, [_line_snapshot(d) for d in order.details])
    header_changes = {k: {"before": before_header[k], "after": v} for k, v in after_header.items() if before_header[k] != v}
    if lines or header_changes:
        audit(db, order, "Modificación", user, {"header": header_changes, "lines": lines})
    db.commit()
    return order


def cancel_order(db: Session, order_id: int, user: User) -> OrderHeader:
    order = get_order_for_update(db, order_id)
    _ensure_editable(order, "anular")
    order.status = OrderStatus.CANCELLED.value
    audit(db, order, "Anulación", user, {"header": _header_snapshot(order)})
    db.commit()
    return order


def refresh_status(order: OrderHeader) -> None:
    if order.status == OrderStatus.CANCELLED.value:
        return
    invoiced = [d for d in order.details if (d.invoiced_qty or 0) > 0]
    if not invoiced:
        order.status = OrderStatus.OPEN.value
    elif all(d.pending_qty <= 0 for d in order.details):
        order.status = OrderStatus.INVOICED.value
    else:
        order.status = OrderStatus.PARTIAL.value


def mark_migrated(order: OrderHeader, ref: str | None, sai_type: str | None, sai_number: int | None) -> None:
    order.migration_status = MigrationStatus.MIGRATED.value
    order.migration_ref = ref
    order.sai_type = sai_type
    order.sai_number = sai_number
    order.migration_error = None
    order.migrated_at = datetime.now(timezone.utc)
