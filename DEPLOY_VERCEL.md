# Despliegue en Vercel + Neon (temporal, mientras se monta Azure)

Dos proyectos de Vercel conectados al **mismo repositorio** de GitHub:

| Proyecto | Root Directory | Dirección |
|---|---|---|
| `factura-pedidos-api` | `backend` | `https://factura-pedidos-api.vercel.app` |
| `factura-pedidos-web` | `frontend` | `https://factura-pedidos-web.vercel.app` (la que usan todos) |

La web reenvía `/api` y `/admin` al backend (`frontend/vercel.json`): para el navegador y el
migrador hay un solo dominio. Cada `git push` a `main` actualiza los dos proyectos.

## 1. Base de datos en Neon

1. Cree un proyecto **nuevo**, con **PostgreSQL 16** (la misma versión del servidor de Azure, para
   poder pasar los datos después) y región **AWS US East (N. Virginia)**, cerca de Vercel.
2. **Connect** → deje activo *Connection pooling* → copie la cadena `postgresql://...-pooler...`.

## 2. Tablas y usuarios (una vez, en el equipo de desarrollo)

Doble clic en `deploy\vercel\preparar-base.bat`. Pide la cadena de Neon y crea las tablas, la
empresa, su administrador y el superadministrador de `/admin`. Si la base ya tiene empresas, avisa
antes de tocarla.

## 3. Proyecto del backend

Vercel → **Add New → Project** → importe el repositorio:

* **Project Name:** `factura-pedidos-api`
* **Root Directory:** `backend`
* **Framework Preset:** FastAPI (lo detecta solo)
* **Environment Variables:**

| Variable | Valor |
|---|---|
| `DATABASE_URL` | La cadena de Neon (con `-pooler` y `sslmode=require`) |
| `SECRET_KEY` | Doble clic en `deploy\vercel\generar-clave.bat` y pegar |
| `FRONTEND_URL` | `https://factura-pedidos-web.vercel.app` |

Al terminar, `https://factura-pedidos-api.vercel.app/api/health` debe responder `{"status":"ok"}`.

> Si Vercel asigna otro dominio porque el nombre está ocupado, cámbielo en `frontend/vercel.json`
> (aparece dos veces) y haga `git push`.

## 4. Proyecto del frontend

**Add New → Project** → el mismo repositorio:

* **Project Name:** `factura-pedidos-web`
* **Root Directory:** `frontend`
* **Framework Preset:** Vite
* Sin variables de entorno.

Si el dominio queda distinto, corrija `FRONTEND_URL` en el proyecto del backend y haga *Redeploy*.

## 5. Probar y conectar el migrador

1. `https://factura-pedidos-web.vercel.app/demo`: entra el administrador de la empresa.
2. `https://factura-pedidos-web.vercel.app/admin`: entra el superadministrador → **Generar clave**.
3. En el formulario del migrador: URL `https://factura-pedidos-web.vercel.app` y esa clave.

## Si algo falla

| Síntoma | Causa |
|---|---|
| El backend da error 500 | Falta una variable. Vercel → proyecto → *Logs*. Tras cambiar variables hay que hacer *Redeploy* |
| La web abre pero no inicia sesión (404 o 502 en `/api`) | El dominio del backend no es el de `frontend/vercel.json` |
| `relation ... does not exist` | Falta el paso 2, o `DATABASE_URL` es de otra base |

**Versiones nuevas con cambios en las tablas:** ejecute otra vez `preparar-base.bat` antes del `git push`
(en Vercel las tablas no se actualizan solas).

## Pasar a Azure

Instale el servidor con `instalar\INSTALAR.bat` ([DEPLOY_AZURE.md](DEPLOY_AZURE.md)) y traiga los datos
con `instalar\5-traer-datos-neon.ps1`. Después cambie la URL en cada migrador (la clave no cambia).
