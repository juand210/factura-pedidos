from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.database import init_db, init_public, tenant_schemas
from app.routers import admin, auth, catalogs, company, invoices, orders, payments, salesmen, sync, users
from app.tenancy import CODE_RE, RESERVED_CODES


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.auto_init_db:
        # Tablas comunes y, por si hubo cambios en los modelos, las de cada empresa
        init_public()
        for schema in tenant_schemas():
            init_db(schema)
    yield


app = FastAPI(
    title=settings.APP_NAME,
    lifespan=lifespan,
    docs_url="/docs" if settings.docs_enabled else None,
    redoc_url=None,
    openapi_url="/openapi.json" if settings.docs_enabled else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


for r in (auth.router, company.router, users.router, catalogs.router, salesmen.router, invoices.router, orders.router, payments.router, sync.router,
          admin.router, admin.public):
    app.include_router(r, prefix="/api")


@app.get("/api/health", tags=["health"])
def health():
    return {"status": "ok"}


app.include_router(admin.page)  # formulario /admin (fuera de /api)


# Frontend compilado servido por el mismo backend (despliegue en un solo servidor de Azure)
FRONTEND = Path(settings.FRONTEND_DIR) if settings.FRONTEND_DIR else None
if FRONTEND and (FRONTEND / "index.html").is_file():
    if (FRONTEND / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")
else:
    FRONTEND = None


# Direcciones de la app (/, /fragancias/login, /fragancias/orders/3...). Va al final para no tapar
# /docs, /admin ni /api: con FRONTEND_DIR se entrega index.html; si no, se redirige a FRONTEND_URL.
@app.get("/", include_in_schema=False)
@app.get("/{code}", include_in_schema=False)
@app.get("/{code}/{rest:path}", include_in_schema=False)
def to_frontend(code: str = "", rest: str = ""):
    if FRONTEND is not None:
        static = (FRONTEND / code).resolve() if code and not rest else None
        # Archivos sueltos de la raíz del build (favicon, logo...), sin salir de la carpeta
        if static and static.is_file() and FRONTEND.resolve() in static.parents:
            return FileResponse(static)
        if code and (not CODE_RE.match(code.lower()) or code.lower() in RESERVED_CODES):
            raise HTTPException(status_code=404, detail="Not Found")
        return FileResponse(FRONTEND / "index.html", headers={"Cache-Control": "no-cache"})
    if code and (not CODE_RE.match(code.lower()) or code.lower() in RESERVED_CODES):
        raise HTTPException(status_code=404, detail="Not Found")
    if not settings.FRONTEND_URL:  # sin página web que mostrar: redirigir a "/" sería un ciclo
        raise HTTPException(status_code=404, detail="Falta FRONTEND_URL (dirección de la página web)")
    path = f"/{code.lower()}" + (f"/{rest}" if rest else "") if code else "/"
    return RedirectResponse(settings.FRONTEND_URL.rstrip("/") + path, status_code=307)
