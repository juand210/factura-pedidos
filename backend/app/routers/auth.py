from fastapi import APIRouter, Depends, Form, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.database import public_session, session_for
from app.models import User
from app.schemas.auth import MeOut, PasswordChange, TenantPublic, Token
from app.security import (
    _DUMMY_HASH,
    authenticate,
    check_login_allowed,
    create_access_token,
    get_current_user,
    get_db,
    hash_password,
    register_login_failure,
    register_login_success,
    verify_password,
)
from app.tenancy import normalize_code, tenant_by_code

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=Token)
def login(
    form: OAuth2PasswordRequestForm = Depends(),
    tenant: str | None = Form(None, description="Código de la empresa (en Swagger se puede usar client_id)"),
):
    code = normalize_code(tenant or form.client_id or "")
    username = form.username.strip()
    lock_key = f"{code}:{username}"
    check_login_allowed(lock_key)
    bad_credentials = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Empresa, usuario o contraseña incorrectos",
        headers={"WWW-Authenticate": "Bearer"},
    )
    with public_session() as pdb:
        company = tenant_by_code(pdb, code) if code else None
    if company is None or not company.is_active:
        verify_password(form.password, _DUMMY_HASH)  # mismo tiempo de respuesta que con empresa válida
        register_login_failure(lock_key)
        raise bad_credentials
    with session_for(company.schema_name) as db:
        user = authenticate(db, username, form.password)
    if user is None:
        register_login_failure(lock_key)
        raise bad_credentials
    register_login_success(lock_key)
    token, expires_in = create_access_token(user, company)
    return Token(access_token=token, expires_in=expires_in)


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    tenant = db.info["tenant"]
    return MeOut.model_validate(user).model_copy(update={"tenant": TenantPublic.model_validate(tenant)})


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    data: PasswordChange,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not verify_password(data.current_password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="La contraseña actual no es correcta")
    user.hashed_password = hash_password(data.new_password)
    db.commit()
