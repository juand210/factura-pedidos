# App Facturas + Pedidos

Copia de *app-facturas* con el módulo de **pedidos** (la funcionalidad de la app PHP Pedidos-Web)
y despliegue en una **VM Windows de Azure** como servicios de Windows (ver [DEPLOY_AZURE.md](DEPLOY_AZURE.md) y `deploy/windows/`); el proyecto original queda igual.

## Pedidos

* **Vendedor** (pantalla *Usuarios*, solo administradores): vendedor de SAI, bodega, lista de precios
  (PRICE…PRICE5 fija o "según el nivel del cliente", `CUST.NIVEL` 1‑6) y "solo ve sus clientes".
* **Nuevo pedido:** cliente (solo los suyos si aplica) → dirección de envío (sucursales `SHIPTO`) →
  cartera del cliente (`CARPRO`, con aviso de vencidos) → ítems con el precio de su lista (no se
  modifica; precio 0 no se permite), cantidad > 0, descuento 0‑100, "para cambio" (no suma al total)
  y comentario por línea → fecha de entrega, orden de compra, forma de pago (la del cliente por
  defecto) y nota.
* Se puede **editar o anular** mientras no haya pasado a SAI. Bitácora de creación, cambios,
  sincronización y facturación. Imprimir / PDF desde el detalle. Total de pedidos del día.
* **Sincronización:** el migrador graba el pedido en SAI (`PEDIDOE`/`PEDIDOD`, estado `PENDIENTE`)
  y devuelve tipo y número. **Solo entonces** se puede cargar en una factura ("Facturar" en el pedido
  o "Pedido" al hacer la factura), con lo pendiente como máximo.
* Al pasar la factura a SAI, el migrador la graba como SAI factura un pedido: `OE.TIPO_PEDIDO` /
  `PONUMBER`, `OEDET.NUMERO_PEDIDO` / `DOC_RESPALDO` / `NUMERO_RESPALDO` / `NUMITEM`, y actualiza
  `PEDIDOD.QTYSHIP` + `ESTADO` (PARCIAL / DESPACHADO), `PEDIDOE.PONUMBER` + `ESTADO` y `PEDFACT`.

---

Sistema de facturación sencillo con backend y frontend separados.

```
app-facturas/
├── backend/    FastAPI + SQLAlchemy 2 + PostgreSQL + JWT
├── frontend/   React + Vite
└── migrador/   Servicio de Windows: SAI (Firebird) ⇄ nube  (ver migrador/README.md)
```

## Backend

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env          # y cambiar SECRET_KEY
python -m app.cli create-user admin --full-name "Administrador"
python -m app.cli seed-demo     # opcional: catálogos de prueba
uvicorn app.main:app --reload --port 8000
```

Documentación interactiva: http://127.0.0.1:8000/docs (botón *Authorize* para usar el token).

### Configuración de la base de datos

Toda la configuración está en `backend/.env` (plantilla: `.env.example`), la lee
`app/config.py`:

```ini
DB_HOST=127.0.0.1
DB_PORT=5432
DB_NAME=app_facturas
DB_USER=postgres
DB_PASSWORD=su-clave
DB_SCHEMA=pruebas      # pruebas | prod
DB_SSLMODE=require     # Neon / nube (vacío en local)
DB_CHANNEL_BINDING=require
DB_POOL_SIZE=5
DB_MAX_OVERFLOW=10
DB_ECHO=false          # true = muestra el SQL en consola
```

Alternativa: `DATABASE_URL=postgresql://usuario:clave@host:5432/base` reemplaza los
`DB_*` (útil en Render/Neon). Las variables de entorno del sistema tienen prioridad
sobre el archivo.

**Esquemas:** la base tiene dos esquemas con las mismas tablas, `pruebas` y `prod`.
`DB_SCHEMA` decide en cuál trabaja la app; el esquema y sus tablas se crean solos al
arrancar si no existen. Las tablas van calificadas con el esquema (`prod.items`), así
que no depende de `search_path` (necesario con el pooler de Neon).
`GET /api/health` indica el esquema activo.

Crear la base antes del primer arranque:

```sql
CREATE DATABASE app_facturas;
```

Las tablas se crean al iniciar (`create_all`).

### Modelos (tablas)

| Modelo          | Tabla             | Origen                          |
|-----------------|-------------------|---------------------------------|
| `Item`          | `items`           | Servicio de migración (externo) |
| `ThirdParty`    | `third_parties`   | Servicio de migración (externo) |
| `PaymentMethod` | `payment_methods` | Servicio de migración (externo) |
| `InvoiceHeader` | `invoice_headers` | Frontend                        |
| `InvoiceDetail` | `invoice_details` | Frontend                        |
| `Payment`       | `payments`        | Frontend                        |
| `User`          | `users`           | CLI (`python -m app.cli`)       |

El migrador debe hacer *upsert* por la llave natural: `items.code`,
`third_parties.identification`, `payment_methods.code`. Para dar de baja un
registro se marca `is_active = false` (no borrar: puede estar en facturas).

### Endpoints (`/api`)

| Método | Ruta                              | Descripción                                   |
|--------|-----------------------------------|-----------------------------------------------|
| POST   | `/auth/login`                     | Login (form `username`, `password`) → JWT     |
| GET    | `/auth/me`                        | Usuario actual                                |
| POST   | `/auth/change-password`           | Cambiar la propia contraseña                  |
| GET    | `/users`                          | Listar usuarios (solo admin)                  |
| POST   | `/users`                          | Crear usuario (solo admin)                    |
| GET    | `/users/{id}`                     | Ver usuario (solo admin)                      |
| PATCH  | `/users/{id}`                     | Editar nombre, clave, activo, admin (solo admin) |
| GET    | `/items?search=`                  | Ítems (solo lectura)                          |
| GET    | `/third-parties?search=`          | Terceros (solo lectura)                       |
| GET    | `/payment-methods`                | Métodos de pago (solo lectura)                |
| GET    | `/invoices`                       | Listado con filtros y paginación              |
| POST   | `/invoices`                       | Crear factura (encabezado + detalle + pagos opcionales) |
| GET    | `/invoices/{id}`                  | Factura con detalle y pagos                   |
| PUT    | `/invoices/{id}`                  | Editar (solo si no tiene pagos ni está anulada) |
| POST   | `/invoices/{id}/cancel`           | Anular (solo sin pagos)                       |
| GET    | `/invoices/{id}/payments`         | Pagos de la factura                           |
| POST   | `/invoices/{id}/payments`         | Registrar pago (no puede superar el saldo)    |
| GET    | `/payments`                       | Listado de pagos                              |
| POST   | `/payments/{id}/void`             | Anular pago (los pagos no se borran)          |
| *      | `/sync/*`                         | API del migrador (cabecera `X-API-Key` = `MIGRATOR_API_KEY`) |

### Reglas de negocio

- Los totales se calculan en el servidor: `subtotal = cant × precio`,
  `descuento = subtotal × %dto`, `IVA = (subtotal − descuento) × %IVA del ítem`.
- Número consecutivo automático `FV-000001`.
- Al crear (o editar) una factura se pueden enviar `payments`; se guardan en la misma
  transacción: si un pago es inválido o la suma supera el total, no se guarda nada.
- Estado: `open` → `partial` → `paid` según los pagos; `cancelled` al anular.

### Seguridad

- JWT HS256 con expiración (`ACCESS_TOKEN_EXPIRE_MINUTES`), todas las rutas
  excepto login y health lo requieren.
- Contraseñas con bcrypt; bloqueo temporal tras `LOGIN_MAX_ATTEMPTS` intentos fallidos.
- CORS restringido a `CORS_ORIGINS`, cabeceras de seguridad, `/docs` desactivable.
- En producción: `DOCS_ENABLED=false`, `SECRET_KEY` propio y HTTPS.

## Frontend

```bash
cd frontend
npm install
npm run dev      # http://localhost:5173
```

En desarrollo Vite redirige `/api` al backend en el puerto 8000. Para producción,
`npm run build` genera `dist/`; si la API está en otro dominio definir
`VITE_API_URL=https://api.midominio.com/api` antes del build.
