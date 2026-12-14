import threading
import time
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.database import PlatformAdmin, Tenant, public_session, session_for
from app.models import User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


# ── Contraseñas ───────────────────────────────────────────────────────────────

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


# Hash fijo para comparar cuando el usuario no existe y que el tiempo de
# respuesta no revele qué usuarios están registrados
_DUMMY_HASH = hash_password("dummy-password-for-timing")


# ── JWT ───────────────────────────────────────────────────────────────────────

def _encode(payload: dict) -> tuple[str, int]:
    expires_in = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    now = datetime.now(timezone.utc)
    payload = {**payload, "iat": now, "exp": now + timedelta(seconds=expires_in)}
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM), expires_in


def create_access_token(user: User, tenant: Tenant) -> tuple[str, int]:
    return _encode({
        "sub": str(user.id),
        "username": user.username,
        "type": "access",
        # El token solo vale en la empresa (y el esquema) donde se emitió
        "tid": tenant.id,
        "schema": tenant.schema_name,
    })


def create_platform_token(admin: PlatformAdmin) -> tuple[str, int]:
    return _encode({"sub": str(admin.id), "username": admin.username, "type": "platform"})


def _credentials_exception() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="No se pudo validar las credenciales",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _decode(token: str, kind: str) -> dict:
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
        if payload.get("type") != kind:
            raise _credentials_exception()
        int(payload["sub"])
        return payload
    except (jwt.PyJWTError, ValueError, TypeError):
        raise _credentials_exception()


def get_token_payload(token: str = Depends(oauth2_scheme)) -> dict:
    payload = _decode(token, "access")
    if not isinstance(payload.get("tid"), int) or not isinstance(payload.get("schema"), str):
        raise _credentials_exception()
    return payload


def get_db(payload: dict = Depends(get_token_payload)):
    """Sesión en el esquema de la empresa del token (si la empresa sigue activa y con ese esquema)."""
    try:
        db = session_for(payload["schema"])
    except ValueError:
        raise _credentials_exception()
    try:
        tenant = db.get(Tenant, payload["tid"])
        if tenant is None or not tenant.is_active or tenant.schema_name != payload["schema"]:
            raise _credentials_exception()
        db.info["tenant"] = tenant
        yield db
    finally:
        db.close()


def get_current_user(payload: dict = Depends(get_token_payload), db: Session = Depends(get_db)) -> User:
    user = db.get(User, int(payload["sub"]))
    if user is None or not user.is_active:
        raise _credentials_exception()
    return user


def get_current_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Requiere permisos de administrador")
    return user


def get_platform_db():
    db = public_session()
    try:
        yield db
    finally:
        db.close()


def get_platform_admin(token: str = Depends(oauth2_scheme), db: Session = Depends(get_platform_db)) -> PlatformAdmin:
    payload = _decode(token, "platform")
    admin = db.get(PlatformAdmin, int(payload["sub"]))
    if admin is None or not admin.is_active:
        raise _credentials_exception()
    return admin


# ── Bloqueo por intentos fallidos (en memoria, por usuario) ──────────────────
# Suficiente para una sola instancia; con varios workers usar Redis o la BD.

_attempts: dict[str, tuple[int, float]] = {}
_attempts_lock = threading.Lock()


def check_login_allowed(username: str) -> None:
    key = username.lower()
    with _attempts_lock:
        fails, locked_until = _attempts.get(key, (0, 0.0))
        if locked_until and locked_until > time.time():
            minutes = int((locked_until - time.time()) // 60) + 1
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Usuario bloqueado temporalmente. Intente de nuevo en {minutes} minuto(s).",
            )


def register_login_failure(username: str) -> None:
    key = username.lower()
    with _attempts_lock:
        fails, _ = _attempts.get(key, (0, 0.0))
        fails += 1
        locked_until = 0.0
        if fails >= settings.LOGIN_MAX_ATTEMPTS:
            locked_until = time.time() + settings.LOGIN_LOCK_MINUTES * 60
            fails = 0
        _attempts[key] = (fails, locked_until)


def register_login_success(username: str) -> None:
    with _attempts_lock:
        _attempts.pop(username.lower(), None)


def authenticate(db: Session, username: str, password: str, model=User):
    user = db.query(model).filter(model.username == username).first()
    if user is None:
        verify_password(password, _DUMMY_HASH)
        return None
    if not verify_password(password, user.hashed_password) or not user.is_active:
        return None
    return user
