# App Facturas — Backend

API de facturación con FastAPI, SQLAlchemy 2 y PostgreSQL (Neon), autenticación JWT y una
API de sincronización para el migrador local de SAI (Firebird).

## Instalación

```bash
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env            # completar los valores (ver abajo)
python -m app.cli create-superadmin soporte          # usuario de /admin
python -m app.cli create-tenant --code demo --name "Demostración" --demo
python -m app.cli create-user demo admin --full-name "Administrador"
uvicorn app.main:app --reload --port 8000
```

Documentación interactiva: http://127.0.0.1:8000/docs (botón **Authorize** para usar el token).

## Configuración (`.env`)

| Variable | Uso |
|---|---|
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Conexión a PostgreSQL |
| `DB_SSLMODE`, `DB_CHANNEL_BINDING` | `require` en Neon; vacíos en local |
| `DATABASE_URL` | Opcional: URL completa, reemplaza los `DB_*` |
| `SECRET_KEY` | Firma de los JWT. Generar: `python -c "import secrets; print(secrets.token_urlsafe(64))"` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Duración del token |
| `CORS_ORIGINS` | Orígenes del frontend permitidos, separados por coma |
| `DOCS_ENABLED` | Mostrar Swagger en `/docs` (por defecto sí; los endpoints igual exigen JWT) |
| `FRONTEND_URL` | URL del frontend para los enlaces de cada empresa en `/admin` (por defecto la de Vercel) |

El archivo `.env` **no se sube al repositorio**.

## Multiempresa

Cada empresa (cliente) tiene **su propio esquema** de PostgreSQL con todas sus tablas, sus usuarios
y su consecutivo de facturas. Las empresas viven en `public.tenants`.

* **Frontend:** la empresa va en la URL: `https://app-facturas-frontend.vercel.app/<código>/invoices`.
  El login envía el código (`tenant`) y el token queda ligado a la empresa y a su esquema; cambiar la
  URL a mano no da acceso a otra empresa.
* **Migrador:** cada empresa tiene su propia clave (`X-API-Key`); la clave determina la empresa.
  En la base solo se guarda su SHA-256: la clave se muestra **una sola vez** al generarla.
* **`/admin`** (superadministrador, tabla `public.platform_admins`): crear empresas (esquema, tablas,
  primer administrador y clave del migrador), editar código/nombre, activar/desactivar, generar
  una clave nueva del migrador y administrar los usuarios de cada empresa. Todo queda en la bitácora
  (`public.app_settings_log`).
* Desactivar una empresa corta de inmediato a sus usuarios y a su migrador.
* Swagger: en **Authorize** escriba el código de la empresa en `client_id`.

Técnicamente las tablas se declaran en un esquema genérico (`tenant`) que cada sesión traduce al
esquema de la empresa (`schema_translate_map`), así funciona con el pooler de Neon. El esquema de
una empresa nueva es su nombre en minúsculas, sin tildes y con espacios o símbolos como `_`
("Fragancias Del Valle" → `fragancias_del_valle`); cambiar después el nombre no cambia el esquema. `python -m app.cli init-db` completa las tablas que falten en
todas las empresas; los cambios de columnas en esquemas existentes se aplican a mano (pendiente: Alembic).

## Endpoints (`/api`)

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/tenants/{código}` | Nombre de la empresa (público, para el login) |
| POST | `/auth/login` | Login (form `username`, `password`, `tenant`) → JWT |
| GET | `/auth/me` | Usuario actual y su empresa |
| POST | `/auth/change-password` | Cambiar la propia contraseña |
| GET/POST | `/users`, PATCH `/users/{id}` | Usuarios (solo administradores) |
| GET | `/items`, `/third-parties`, `/payment-methods?kind=cash\|credit` | Catálogos (solo lectura) |
| * | `/admin/*` | Superadministrador: empresas, claves del migrador y usuarios (formulario en `/admin`) |
| GET | `/invoices`, `/invoices/summary` | Listado con filtros y totales |
| POST | `/invoices` | Crear factura: encabezado + detalle + pagos + forma de pago del saldo |
| GET / PUT | `/invoices/{id}` | Ver / editar (solo sin pagos y no migrada) |
| POST | `/invoices/{id}/cancel` | Anular (solo sin pagos y no migrada) |
| POST | `/invoices/{id}/payments` | Abono posterior (solo formas de pago de contado) |
| POST | `/payments/{id}/void` | Anular pago (no si ya se migró) |
| * | `/sync/*` | API del migrador (cabecera `X-API-Key` de la empresa) |

### API del migrador (`/api/sync`)

| Método | Ruta | Dirección |
|---|---|---|
| GET | `/ping` | Prueba de conexión |
| POST | `/third-parties`, `/items`, `/payment-methods` | SAI → web (upsert por código) |
| POST | `/stock` | SAI → web: existencias (`SUM(ITEMACT.QTY)`) |
| GET | `/invoices/pending?after_id=` | Facturas por pasar a SAI |
| POST | `/invoices/{id}/result` | El migrador informa el documento creado en SAI o el error |

## Reglas de negocio

* Totales calculados en el servidor: `subtotal = cant × precio`, `descuento = subtotal × %dto`,
  `IVA = (subtotal − descuento) × %IVA del ítem`.
* Número consecutivo `FV-000001`; las validaciones se hacen antes de reservar el número
  (una factura rechazada no deja huecos).
* Si los pagos no cubren el total, es obligatoria una forma de pago **a crédito** para el saldo;
  los pagos solo aceptan formas de **contado**.
* Una factura migrada a SAI no se puede editar ni anular, ni anular sus pagos.

## Despliegue en Vercel

Variables de entorno en Vercel (Settings → Environment Variables):

| Variable | ¿Obligatoria? | Valor |
|---|---|---|
| `DATABASE_URL` | Sí | Cadena de conexión de Neon (`postgresql://…-pooler…/neondb?sslmode=require&channel_binding=require`) |
| `SECRET_KEY` | Sí | Clave larga y aleatoria; sin ella el backend no arranca en Vercel |
| `CORS_ORIGINS` | No | URL del frontend cuando se publique |

Todo lo demás tiene valor por defecto y en local se puede cambiar en el `.env`. Al detectar Vercel
(`VERCEL=1`, la pone Vercel) el backend: no usa pool propio (lo hace el pooler de Neon) y no crea
tablas al arrancar. Swagger queda en `/docs` (`DOCS_ENABLED=false` para ocultarlo).

* Vercel detecta la app sola (preset FastAPI, sin configuración): busca `app = FastAPI()` en
  `app/main.py`. No hace falta `vercel.json`.
* Las tablas comunes y las de cada empresa se crean desde `/admin` al dar de alta la empresa (o con
  `python -m app.cli init-db` desde local). El primer superadministrador se crea desde local:
  `python -m app.cli create-superadmin <usuario>`.
* El bloqueo por intentos fallidos de login es por instancia (en memoria); en serverless es una
  protección parcial.

## Seguridad

Contraseñas con bcrypt, JWT con expiración ligado a la empresa y su esquema, bloqueo temporal tras intentos
fallidos de login, CORS restringido, cabeceras de seguridad y claves del migrador por
empresa guardadas solo como hash.
