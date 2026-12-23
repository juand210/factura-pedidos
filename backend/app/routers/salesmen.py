"""Vendedores: se crean, modifican y desactivan en la web (solo administradores).

Los cambios quedan en sai_status = 'pending' y el migrador los graba en VENDEDOR de SAI en su
siguiente ciclo (si tiene activa la sincronización de vendedores). Los que se crean o cambian en
SAI llegan a la web con el catálogo de vendedores.
La lista (GET /salesmen) está en catalogs.py porque la usan todos los usuarios.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import OrderHeader, Salesman, ThirdParty, User
from app.schemas.catalog import SalesmanIn, SalesmanOut
from app.security import get_current_admin, get_db

router = APIRouter(prefix="/salesmen", tags=["salesmen"], dependencies=[Depends(get_current_admin)])

MAX_CODE = 32767  # VENDEDOR.IDVEND es SMALLINT en SAI
PLACEHOLDERS = (99, 999)  # "SIN VENDEDOR" que trae SAI


def _clean(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


def _get_or_404(db: Session, code: int) -> Salesman:
    s = db.scalar(select(Salesman).where(Salesman.code == code))
    if s is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vendedor no encontrado")
    return s


@router.get("/next-code")
def next_code(db: Session = Depends(get_db)):
    """Siguiente código libre: el mayor + 1, sin contar los 'Sin vendedor' de SAI (99 y 999)."""
    top = db.scalar(select(func.max(Salesman.code)).where(Salesman.code.not_in(PLACEHOLDERS))) or 0
    code = top + 1
    while code <= MAX_CODE and (code in PLACEHOLDERS or db.scalar(select(Salesman.id).where(Salesman.code == code))):
        code += 1
    return {"code": code}


@router.post("", response_model=SalesmanOut, status_code=status.HTTP_201_CREATED)
def create_salesman(data: SalesmanIn, db: Session = Depends(get_db)):
    code = data.code or next_code(db)["code"]
    if code > MAX_CODE:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="No hay códigos libres")
    if db.scalar(select(Salesman.id).where(Salesman.code == code)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Ya existe el vendedor {code}")
    s = Salesman(code=code, name=data.name.strip(), phone=_clean(data.phone),
                 identification=_clean(data.identification), is_active=data.is_active,
                 in_sai=False, sai_status="pending")
    db.add(s)
    db.commit()
    return s


@router.put("/{code}", response_model=SalesmanOut)
def update_salesman(code: int, data: SalesmanIn, db: Session = Depends(get_db)):
    s = _get_or_404(db, code)
    if data.code is not None and data.code != code:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="El código de un vendedor no se puede cambiar")
    values = {"name": data.name.strip(), "phone": _clean(data.phone),
              "identification": _clean(data.identification), "is_active": data.is_active}
    if any(getattr(s, k) != v for k, v in values.items()):
        for k, v in values.items():
            setattr(s, k, v)
        s.sai_status, s.sai_error = "pending", None
        db.commit()
    return s


@router.delete("/{code}", status_code=status.HTTP_204_NO_CONTENT)
def delete_salesman(code: int, db: Session = Depends(get_db)):
    """Solo se borra si aún no está en SAI y nadie lo usa; si no, se debe desactivar."""
    s = _get_or_404(db, code)
    if s.in_sai:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="El vendedor ya está sincronizado: no se puede borrar, desactívelo")
    used = db.scalar(select(User.id).where(User.salesman_code == code).limit(1)) \
        or db.scalar(select(ThirdParty.id).where(ThirdParty.salesman_code == code).limit(1)) \
        or db.scalar(select(OrderHeader.id).where(OrderHeader.salesman_code == code).limit(1))
    if used:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="El vendedor está asignado a usuarios, clientes o pedidos: desactívelo")
    db.delete(s)
    db.commit()
