"""Configuración de la empresa guardada en la base (tabla settings del esquema de la empresa)."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.setting import Setting
from app.schemas.setting import CompanySettings


def get_settings(db: Session) -> CompanySettings:
    stored = {s.key: s.value for s in db.scalars(select(Setting))}
    fields = CompanySettings.model_fields
    return CompanySettings(**{k: v for k, v in stored.items() if k in fields and v is not None})


def save_settings(db: Session, data: CompanySettings, username: str) -> CompanySettings:
    clean = data.model_copy(update={
        "invoice_doc_type": data.invoice_doc_type.strip(),
        "order_doc_type": data.order_doc_type.strip(),
        "price_list": data.price_list.strip().upper() or "PRICE",
        "warehouse": data.warehouse.strip(),
        "stock_warehouses": sorted({w.strip() for w in data.stock_warehouses if w.strip()}),
        "credit_classes": sorted({c.strip().upper() for c in data.credit_classes if c.strip()}),
        "sai_user": data.sai_user.strip().upper() or "ADMIN",
        "receivable_type": data.receivable_type.strip().upper() or "CC",
    })
    existing = {s.key: s for s in db.scalars(select(Setting))}
    for key, value in clean.model_dump().items():
        row = existing.get(key)
        if row is None:
            db.add(Setting(key=key, value=value, updated_by=username))
        elif row.value != value:
            row.value, row.updated_by = value, username
    db.commit()
    return clean


def migrator_settings(db: Session) -> dict:
    """Los mismos parámetros con los nombres del migrador. Los vacíos no se envían: el migrador usa su valor."""
    s = get_settings(db)
    out = {
        "tipo_documento": s.invoice_doc_type,
        "tipo_pedido": s.order_doc_type,
        "campo_precio": s.price_list,
        "bodega_default": s.warehouse,
        "bodegas_existencias": s.stock_warehouses,
        "clases_credito": s.credit_classes,
        "usuario_default": s.sai_user,
        "tipo_cartera_default": s.receivable_type,
        "mover_inventario": s.move_inventory,
    }
    return {k: v for k, v in out.items() if v not in ("", None)}
