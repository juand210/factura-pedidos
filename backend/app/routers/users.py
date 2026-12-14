from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import BillingUser, User
from app.schemas.auth import UserCreate, UserOut, UserUpdate
from app.security import get_current_admin, get_db, hash_password

router = APIRouter(prefix="/users", tags=["users"], dependencies=[Depends(get_current_admin)])


def _sai_user(db: Session, code: str | None) -> str | None:
    """Usuario de facturación de SAI: si el migrador ya los cargó, debe ser uno de ellos."""
    code = (code or "").strip()
    if not code:
        return None
    known = db.scalars(select(BillingUser.code).where(BillingUser.is_active.is_(True))).all()
    if known:
        match = next((k for k in known if k.upper() == code.upper()), None)
        if match is None:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"El usuario de facturación {code} no existe en SAI (FATIPDOC)")
        return match
    return code


def _get_or_404(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuario no encontrado")
    return user


@router.get("", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db)):
    return db.scalars(select(User).order_by(User.username)).all()


@router.get("/{user_id}", response_model=UserOut)
def get_user(user_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, user_id)


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(data: UserCreate, db: Session = Depends(get_db)):
    exists = db.scalar(select(User.id).where(func.lower(User.username) == data.username.lower()))
    if exists:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="El nombre de usuario ya existe")
    user = User(
        username=data.username,
        full_name=data.full_name.strip(),
        hashed_password=hash_password(data.password),
        is_admin=data.is_admin,
        is_active=True,
        salesman_code=data.salesman_code,
        warehouse=(data.warehouse or "").strip() or None,
        price_list=data.price_list,
        sai_user=_sai_user(db, data.sai_user),
        own_customers_only=data.own_customers_only,
    )
    db.add(user)
    db.commit()
    return user


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    data: UserUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    user = _get_or_404(db, user_id)
    # Evita que el administrador se bloquee a sí mismo
    if user.id == admin.id and (data.is_active is False or data.is_admin is False):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No puede desactivarse ni quitarse el rol de administrador a sí mismo",
        )
    if data.full_name is not None:
        user.full_name = data.full_name.strip()
    if data.password is not None:
        user.hashed_password = hash_password(data.password)
    if data.is_active is not None:
        user.is_active = data.is_active
    if data.is_admin is not None:
        user.is_admin = data.is_admin
    # Configuración de pedidos: lo enviado se aplica aunque sea vacío (para poder quitarlo)
    for field in ("salesman_code", "price_list"):
        if field in data.model_fields_set:
            setattr(user, field, getattr(data, field))
    if "sai_user" in data.model_fields_set:
        user.sai_user = _sai_user(db, data.sai_user)
    if "warehouse" in data.model_fields_set:
        user.warehouse = (data.warehouse or "").strip() or None
    if data.own_customers_only is not None:
        user.own_customers_only = data.own_customers_only
    db.commit()
    return user
