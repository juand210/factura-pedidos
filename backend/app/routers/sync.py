"""API para el servicio migrador local (Firebird).

Autenticación: cabecera X-API-Key = clave del migrador de la empresa (se genera en /admin).
La clave determina la empresa (esquema) donde se lee y escribe.
  Firebird -> nube : terceros (CUST), ítems (ITEM) y formas de pago (FOR_PAGO)
  nube -> Firebird : facturas con su detalle y pagos (OE / OEDET / PAGOS)
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.database import public_session, session_for
from app.models import (
    InvoiceHeader,
    InvoiceStatus,
    Item,
    MigrationStatus,
    OrderHeader,
    OrderStatus,
    Payment,
    PaymentMethod,
    Receivable,
    Salesman,
    BillingUser,
    DocumentType,
    Warehouse,
    ThirdParty,
    ThirdPartyBranch,
)
from app.schemas.sync import (
    BranchBatch,
    InvoiceSync,
    ItemBatch,
    MigrationResult,
    OrderMigrationResult,
    OrderSync,
    PaymentMethodBatch,
    ReceivableBatch,
    SalesmanBatch,
    SalesmanResult,
    BillingUserBatch,
    DocumentTypeBatch,
    WarehouseBatch,
    StockBatch,
    ThirdPartyBatch,
    UpsertResult,
)
from app.services import order_service
from app.services.invoice_service import apply_sai_balances, q2
from app.tenancy import tenant_by_key


def get_sync_db(x_api_key: str | None = Header(None)):
    """La clave del migrador identifica la empresa: cada migrador solo escribe en la suya."""
    invalid = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Clave del migrador inválida")
    if not x_api_key or len(x_api_key) > 200:
        raise invalid
    with public_session() as pdb:
        tenant = tenant_by_key(pdb, x_api_key)
        if tenant is None or not tenant.is_active:
            raise invalid
        now = datetime.now(timezone.utc)
        if tenant.last_sync_at is None or (now - tenant.last_sync_at).total_seconds() > 60:
            tenant.last_sync_at = now  # para ver en /admin si el migrador está conectado
            pdb.commit()
    db = session_for(tenant.schema_name)
    db.info["tenant"] = tenant
    try:
        yield db
    finally:
        db.close()


router = APIRouter(prefix="/sync", tags=["sync (migrador)"])


@router.get("/ping")
def ping(db: Session = Depends(get_sync_db)):
    tenant = db.info["tenant"]
    return {"status": "ok", "schema": tenant.schema_name, "tenant": tenant.code, "tenant_name": tenant.name}


# ── Catálogos ─────────────────────────────────────────────────────────────────

def _upsert(db: Session, model, key_attr: str, rows: list[dict]) -> UpsertResult:
    """Inserta o actualiza por la llave natural; solo escribe lo que cambió."""
    key_col = getattr(model, key_attr)
    keys = [r[key_attr] for r in rows]
    existing = {getattr(o, key_attr): o for o in db.scalars(select(model).where(key_col.in_(keys)))}
    created = updated = unchanged = 0
    seen = set()
    for row in rows:
        key = row[key_attr]
        if key in seen:  # llaves repetidas en el lote: gana la primera
            continue
        seen.add(key)
        obj = existing.get(key)
        if obj is None:
            db.add(model(**row))
            created += 1
            continue
        changed = False
        for field, value in row.items():
            if getattr(obj, field) != value:
                setattr(obj, field, value)
                changed = True
        updated += changed
        unchanged += not changed
    db.commit()
    return UpsertResult(received=len(rows), created=created, updated=updated, unchanged=unchanged)


def _clean(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


@router.post("/third-parties", response_model=UpsertResult)
def sync_third_parties(batch: ThirdPartyBatch, db: Session = Depends(get_sync_db)):
    rows = [{
        "identification": t.identification.strip(),
        "name": t.name.strip(),
        "email": _clean(t.email),
        "phone": _clean(t.phone),
        "address": _clean(t.address),
        "price_level": _clean(t.price_level),
        "salesman_code": t.salesman_code,
        "payment_method_code": _clean(t.payment_method_code),
        "credit_limit": q2(t.credit_limit),
        "is_active": t.is_active,
    } for t in batch.items]
    return _upsert(db, ThirdParty, "identification", rows)


def _third_party_ids(db: Session, identifications) -> dict[str, int]:
    ids = list({i.strip() for i in identifications})
    found = {}
    for i in range(0, len(ids), 1000):
        found.update(db.execute(select(ThirdParty.identification, ThirdParty.id)
                                .where(ThirdParty.identification.in_(ids[i:i + 1000]))).all())
    return found


@router.post("/branches")
def sync_branches(batch: BranchBatch, db: Session = Depends(get_sync_db)):
    """Sucursales / direcciones de envío (SHIPTO). Upsert por (tercero, SUCCLIENTE)."""
    tps = _third_party_ids(db, [b.identification for b in batch.items])
    existing = {(b.third_party_id, b.code): b for b in db.scalars(
        select(ThirdPartyBranch).where(ThirdPartyBranch.third_party_id.in_(list(tps.values()) or [0])))}
    created = updated = not_found = 0
    for b in batch.items:
        tp_id = tps.get(b.identification.strip())
        if tp_id is None:
            not_found += 1
            continue
        values = {"name": _clean(b.name), "address": _clean(b.address), "phone": _clean(b.phone),
                  "city": _clean(b.city), "is_active": b.is_active}
        obj = existing.get((tp_id, b.code))
        if obj is None:
            obj = ThirdPartyBranch(third_party_id=tp_id, code=b.code, **values)
            db.add(obj)
            existing[(tp_id, b.code)] = obj
            created += 1
        elif any(getattr(obj, k) != v for k, v in values.items()):
            for k, v in values.items():
                setattr(obj, k, v)
            updated += 1
    db.commit()
    return {"received": len(batch.items), "created": created, "updated": updated, "not_found": not_found}


@router.post("/salesmen", response_model=UpsertResult)
def sync_salesmen(batch: SalesmanBatch, db: Session = Depends(get_sync_db)):
    """VENDEDOR de SAI -> web. Los que tienen un cambio de la web sin grabar en SAI no se tocan:
    el migrador los graba primero (salesmen/pending) y en el siguiente envío llegan iguales."""
    pending = set(db.scalars(select(Salesman.code).where(Salesman.sai_status == "pending")))
    rows = [{"code": v.code, "name": v.name.strip(), "phone": _clean(v.phone),
             "identification": _clean(v.identification), "is_active": v.is_active,
             "in_sai": True, "sai_status": "synced", "sai_error": None}
            for v in batch.items if v.code not in pending]
    result = _upsert(db, Salesman, "code", rows)
    return result.model_copy(update={"received": len(batch.items)})


@router.get("/salesmen/pending")
def pending_salesmen(db: Session = Depends(get_sync_db)):
    """Vendedores creados o modificados en la web que faltan en SAI."""
    rows = db.scalars(select(Salesman).where(Salesman.sai_status == "pending").order_by(Salesman.code)).all()
    return [{"code": s.code, "name": s.name, "phone": s.phone, "identification": s.identification,
             "is_active": s.is_active, "in_sai": s.in_sai} for s in rows]


@router.post("/salesmen/{code}/result")
def salesman_result(code: int, data: SalesmanResult, db: Session = Depends(get_sync_db)):
    s = db.scalar(select(Salesman).where(Salesman.code == code))
    if s is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vendedor no encontrado")
    if data.success:
        s.in_sai, s.sai_status, s.sai_error = True, "synced", None
    else:
        s.sai_error = data.message or "Error al grabar en SAI"  # sigue pendiente: se reintenta
    db.commit()
    return {"ok": True}


@router.post("/billing-users", response_model=UpsertResult)
def sync_billing_users(batch: BillingUserBatch, db: Session = Depends(get_sync_db)):
    """FATIPDOC: usuarios de facturación de SAI activos (los que no vienen quedan inactivos)."""
    rows = [{"code": u.code.strip(), "name": u.name.strip() or u.code.strip(),
             "invoice_type": _clean(u.invoice_type), "order_type": _clean(u.order_type),
             "warehouse": _clean(u.warehouse), "branch": u.branch} for u in batch.items]
    return _replace_all(db, BillingUser, rows)


@router.post("/company")
def sync_company(batch: dict, db: Session = Depends(get_sync_db)):
    """Datos de la empresa en SAI (tabla SYS): nombre, NIT, dirección, ciudad, teléfono y correo."""
    from app.routers.company import COMPANY_FIELDS, get_value, set_value
    item = (batch.get("items") or [{}])[0] or {}
    data = {k: (str(item.get(k)).strip()[:150] or None) if item.get(k) is not None else None for k in COMPANY_FIELDS}
    changed = get_value(db, "company") != data
    if changed:
        set_value(db, "company", data, "migrador")
        db.commit()
    return {"received": 1, "created": 0, "updated": int(changed), "unchanged": int(not changed)}


def _replace_all(db: Session, model, rows: list[dict]) -> UpsertResult:
    """Catálogo completo: upsert por código y los que ya no vienen quedan inactivos."""
    for r in rows:
        r["is_active"] = True
    result = _upsert(db, model, "code", rows)
    codes = {r["code"] for r in rows}
    for obj in db.scalars(select(model).where(model.is_active.is_(True))):
        if obj.code not in codes:
            obj.is_active = False
    db.commit()
    return result


@router.get("/settings")
def migrator_settings(db: Session = Depends(get_sync_db)):
    """Parámetros de SAI configurados en la web (Configuración): el migrador los usa en cada ciclo."""
    from app.services.settings_service import migrator_settings as _settings
    return _settings(db)


@router.post("/document-types", response_model=UpsertResult)
def sync_document_types(batch: DocumentTypeBatch, db: Session = Depends(get_sync_db)):
    """TIPDOC: tipos con TIPO = 'FA' (facturas) y 'PE' (pedidos) que se pueden elegir en la web."""
    rows = [{"code": t.code.strip(), "name": t.name.strip() or t.code.strip(), "kind": t.kind, "is_default": t.is_default}
            for t in batch.items]
    return _replace_all(db, DocumentType, rows)


@router.post("/warehouses", response_model=UpsertResult)
def sync_warehouses(batch: WarehouseBatch, db: Session = Depends(get_sync_db)):
    rows = [{"code": w.code.strip(), "name": w.name.strip() or w.code.strip(), "is_default": w.is_default}
            for w in batch.items]
    return _replace_all(db, Warehouse, rows)


@router.post("/receivables")
def sync_receivables(batch: ReceivableBatch, db: Session = Depends(get_sync_db)):
    """Cartera (CARPRO con saldo). El primer lote viene con reset=true y reemplaza toda la cartera."""
    if batch.reset:
        db.execute(delete(Receivable))
    tps = _third_party_ids(db, [r.identification for r in batch.items])
    now = datetime.now(timezone.utc)
    saved = not_found = 0
    for r in batch.items:
        tp_id = tps.get(r.identification.strip())
        if tp_id is None:
            not_found += 1
            continue
        db.add(Receivable(third_party_id=tp_id, doc_type=r.doc_type.strip(), doc_number=r.doc_number.strip(),
                          installment=r.installment, branch_code=r.branch_code, issue_date=r.issue_date,
                          due_date=r.due_date, balance=q2(r.balance), updated_at=now))
        saved += 1
    db.flush()
    # Con el último lote la cartera está completa: saldo y estado de las facturas que ya están en SAI
    invoices = apply_sai_balances(db, as_of=now) if batch.final else 0
    db.commit()
    return {"received": len(batch.items), "saved": saved, "not_found": not_found, "invoices_updated": invoices}


@router.post("/items", response_model=UpsertResult)
def sync_items(batch: ItemBatch, db: Session = Depends(get_sync_db)):
    rows = [{
        "code": i.code.strip(),
        "name": i.name.strip(),
        "unit_price": q2(i.unit_price),
        "price_lists": [{"code": pl.code, "name": pl.name, "price": float(q2(pl.price))} for pl in i.price_lists],
        "tax_rate": q2(i.tax_rate),
        "is_inventory": i.is_inventory,
        "is_active": i.is_active,
    } for i in batch.items]
    return _upsert(db, Item, "code", rows)


@router.post("/stock")
def sync_stock(batch: StockBatch, db: Session = Depends(get_sync_db)):
    """Existencias de SAI (SUM(ITEMACT.QTY) por ítem). Solo llegan los ítems que cambiaron."""
    stocks = {s.code.strip(): s for s in batch.items}
    now = datetime.now(timezone.utc)
    found = set()
    for item in db.scalars(select(Item).where(Item.code.in_(list(stocks)))):
        s = stocks[item.code]
        item.stock = s.stock
        if s.warehouses is not None:
            item.stock_by_warehouse = {k.strip(): float(v) for k, v in s.warehouses.items() if k.strip()}
        item.stock_updated_at = now
        found.add(item.code)
    db.commit()
    # missing: ítems que aún no están en la web; el migrador los vuelve a enviar cuando suba el catálogo
    missing = sorted(set(stocks) - found)
    return {"received": len(stocks), "updated": len(found), "not_found": len(missing), "missing": missing}


@router.post("/payment-methods", response_model=UpsertResult)
def sync_payment_methods(batch: PaymentMethodBatch, db: Session = Depends(get_sync_db)):
    rows = [{"code": p.code.strip(), "name": p.name.strip(), "kind": p.kind, "days": p.days, "is_active": p.is_active}
            for p in batch.items]
    return _upsert(db, PaymentMethod, "code", rows)


# ── Facturas ──────────────────────────────────────────────────────────────────

@router.get("/invoices/pending", response_model=list[InvoiceSync])
def pending_invoices(
    limit: int = Query(20, ge=1, le=100),
    after_id: int = Query(0, ge=0, description="Paginación: solo facturas con id mayor a este"),
    db: Session = Depends(get_sync_db),
):
    """Facturas que aún no están en Firebird (las anuladas antes de migrar no se pasan)."""
    invoices = db.scalars(
        select(InvoiceHeader)
        .where(
            InvoiceHeader.migration_status.in_([MigrationStatus.PENDING.value, MigrationStatus.ERROR.value]),
            InvoiceHeader.status != InvoiceStatus.CANCELLED.value,
            InvoiceHeader.id > after_id,
        )
        .order_by(InvoiceHeader.id)
        .limit(limit)
    ).unique().all()

    result = []
    for inv in invoices:
        result.append(InvoiceSync(
            id=inv.id, number=inv.number, issue_date=inv.issue_date, due_date=inv.due_date, notes=inv.notes,
            subtotal=inv.subtotal, discount_total=inv.discount_total, tax_total=inv.tax_total,
            total=inv.total, paid_total=inv.paid_total, migration_attempts=inv.migration_attempts or 0,
            credit_method_code=inv.credit_method.code if inv.credit_method else None,
            credit_parts=[{"method_code": c["code"], "amount": c["amount"]} for c in (inv.credit_parts or [])],
            doc_type=inv.doc_type, warehouse=inv.warehouse, sai_user=inv.sai_user,
            third_party={"identification": inv.third_party.identification, "name": inv.third_party.name},
            order={
                "number": inv.order.number, "sai_type": inv.order.sai_type, "sai_number": inv.order.sai_number,
                "branch_code": inv.order.branch_code, "salesman_code": inv.order.salesman_code,
                "customer_po": inv.order.customer_po,
            } if inv.order and inv.order.sai_number else None,
            details=[{
                "line": d.line, "item_code": d.item.code, "description": d.description, "warehouse": d.warehouse,
                "order_line": d.order_detail.line if d.order_detail else None,
                "is_bonus": d.is_bonus, "bonus_value": d.bonus_value,
                "quantity": d.quantity, "unit_price": d.unit_price, "discount_rate": d.discount_rate,
                "discount_amount": d.discount_amount, "tax_rate": d.tax_rate, "tax_amount": d.tax_amount,
                "subtotal": d.subtotal, "total": d.total,
            } for d in inv.details],
            payments=[{
                "id": p.id, "method_code": p.payment_method.code, "method_name": p.payment_method.name,
                "payment_date": p.payment_date, "amount": p.amount, "reference": p.reference,
            } for p in inv.payments if not p.is_voided],
        ))
    return result


@router.post("/invoices/{invoice_id}/result")
def invoice_result(invoice_id: int, data: MigrationResult, db: Session = Depends(get_sync_db)):
    """El migrador informa si la factura quedó en Firebird o por qué falló."""
    invoice = db.scalars(
        select(InvoiceHeader).where(InvoiceHeader.id == invoice_id).with_for_update(of=InvoiceHeader)
    ).unique().first()
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Factura no encontrada")

    now = datetime.now(timezone.utc)
    invoice.migration_attempts = (invoice.migration_attempts or 0) + 1
    if data.success:
        invoice.migration_status = MigrationStatus.MIGRATED.value
        invoice.migration_ref = data.document_ref
        invoice.migration_error = None
        invoice.migrated_at = now
        # Los pagos vigentes viajaron con la factura
        for p in db.scalars(select(Payment).where(Payment.invoice_id == invoice.id, Payment.is_voided.is_(False))):
            p.migrated_at = p.migrated_at or now
    elif invoice.migration_status != MigrationStatus.MIGRATED.value:
        invoice.migration_status = MigrationStatus.ERROR.value
        invoice.migration_error = data.message
    db.commit()
    return {"id": invoice.id, "migration_status": invoice.migration_status, "migration_ref": invoice.migration_ref}


# ── Pedidos ───────────────────────────────────────────────────────────────────

@router.get("/orders/pending", response_model=list[OrderSync])
def pending_orders(
    limit: int = Query(20, ge=1, le=100),
    after_id: int = Query(0, ge=0),
    db: Session = Depends(get_sync_db),
):
    """Pedidos que aún no están en SAI (los anulados antes de pasar no se envían)."""
    orders = db.scalars(
        select(OrderHeader).where(
            OrderHeader.migration_status.in_([MigrationStatus.PENDING.value, MigrationStatus.ERROR.value]),
            OrderHeader.status != OrderStatus.CANCELLED.value,
            OrderHeader.id > after_id,
        ).order_by(OrderHeader.id).limit(limit)
    ).unique().all()
    return [OrderSync(
        id=o.id, number=o.number, order_date=o.order_date, delivery_date=o.delivery_date, notes=o.notes,
        customer_po=o.customer_po, branch_code=o.branch_code, salesman_code=o.salesman_code, warehouse=o.warehouse,
        doc_type=o.doc_type, sai_user=o.sai_user,
        payment_method_code=o.payment_method.code if o.payment_method else None,
        created_by=o.created_by.username if o.created_by else "",
        subtotal=o.subtotal, discount_total=o.discount_total, tax_total=o.tax_total, total=o.total,
        bonus_total=o.bonus_total, migration_attempts=o.migration_attempts or 0,
        third_party={"identification": o.third_party.identification, "name": o.third_party.name},
        details=[{
            "line": d.line, "item_code": d.item.code, "description": d.description, "notes": d.notes,
            "warehouse": d.warehouse,
            "is_bonus": d.is_bonus, "quantity": d.quantity, "unit_price": d.unit_price,
            "discount_rate": d.discount_rate, "discount_amount": d.discount_amount, "tax_rate": d.tax_rate,
            "tax_amount": d.tax_amount, "subtotal": d.subtotal, "total": d.total,
        } for d in o.details],
    ) for o in orders]


@router.post("/orders/{order_id}/result")
def order_result(order_id: int, data: OrderMigrationResult, db: Session = Depends(get_sync_db)):
    """El migrador informa si el pedido quedó en SAI (PEDIDOE/PEDIDOD) o por qué falló."""
    order = db.scalars(select(OrderHeader).where(OrderHeader.id == order_id)
                       .with_for_update(of=OrderHeader)).unique().first()
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pedido no encontrado")
    order.migration_attempts = (order.migration_attempts or 0) + 1
    if data.success:
        if not data.sai_type or not data.sai_number:
            raise HTTPException(status_code=422, detail="Falta el tipo y número del pedido en SAI")
        if order.migration_status != MigrationStatus.MIGRATED.value:
            order_service.mark_migrated(order, data.document_ref, data.sai_type, data.sai_number)
            order_service.audit(db, order, "Sincronizado", None, {"sai": data.document_ref})
    elif order.migration_status != MigrationStatus.MIGRATED.value:
        order.migration_status = MigrationStatus.ERROR.value
        order.migration_error = data.message
    db.commit()
    return {"id": order.id, "migration_status": order.migration_status, "migration_ref": order.migration_ref}
