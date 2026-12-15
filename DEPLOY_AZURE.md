# Despliegue en Azure: máquina virtual Windows

> Mientras se monta este servidor, la web puede estar en Vercel: [DEPLOY_VERCEL.md](DEPLOY_VERCEL.md).

Todo queda en **una VM Windows Server en Azure**, sin Docker:
PostgreSQL y el backend corren como **servicios de Windows** y los datos quedan en un disco
administrado de la VM.

**En la VM solo se instala PostgreSQL.** El backend va compilado en `FacturacionWebBackend.exe`,
con Python y todas las librerías adentro, junto con la página web ya compilada. En la VM no hace
falta Python, Node.js ni Docker. IIS es un componente de Windows y lo activa el paso 3.

```
                       ┌──────────── VM Windows Server (Azure) ────────────┐
 Navegadores ─ 443 ──► │ IIS (HTTPS, certificado Let's Encrypt/win-acme)   │
 (vendedores,          │   └─ proxy ─► 127.0.0.1:8000                      │
  todas las empresas)  │        Servicio "FacturacionWebBackend"           │
                       │        FastAPI: /api, /admin + página web         │
                       │          └─► 127.0.0.1:5432                       │
                       │              Servicio "postgresql-x64-16"         │
                       │              datos en el disco F: (disco aparte)  │
                       └──────────────────────▲────────────────────────────┘
                                              │ HTTPS /api/sync (X-API-Key de cada empresa)
           ┌──────────────────────────────────┴───┐   (uno por cliente)
           │ Equipo del cliente donde está SAI    │
           │   Migrador (servicio Windows) ──► Firebird
           └──────────────────────────────────────┘
```

* Desde internet solo se ven los puertos **80/443** (IIS). El backend (8000) y PostgreSQL (5432)
  escuchan únicamente en `127.0.0.1`.
* Es **multiempresa**: una sola instalación atiende a todas; cada empresa queda en
  `https://<dominio>/<código>/` con su propio esquema en la base.
* En los equipos de los clientes **solo se instala el migrador** (`migrador/instalar.bat`).

## Instalación rápida

1. En el equipo de desarrollo: `deploy\windows\compilar.bat` → `build\FacturacionWeb-AAAAMMDD.zip`.
2. Cree la VM (sección 1) con su disco `F:` y apunte el dominio a su IP.
3. En la VM, descomprima el zip en `C:\` y haga doble clic en **`C:\FacturacionWeb\instalar\INSTALAR.bat`**.
   Pide el dominio y la clave de PostgreSQL, instala PostgreSQL 16 si falta y ejecuta los pasos 1 a 4.
4. Saque el certificado HTTPS con win-acme (sección 4).
5. Si viene de Vercel, traiga los datos (sección 9).

Las secciones siguientes explican cada paso por separado.

## 0. Compilar el paquete (en el equipo de desarrollo)

Ejecute `deploy\windows\compilar.bat`. Necesita Python 3.10+ de 64 bits y Node.js, **solo en
ese equipo**. Hace lo siguiente:

* compila la página web;
* compila el backend con PyInstaller;
* deja el paquete en `build\FacturacionWeb-AAAAMMDD.zip`.

```
FacturacionWeb\
  FacturacionWebBackend.exe   backend + Python + librerías (servicio de Windows)
  _internal\                  archivos del ejecutable (no tocar)
  web\                        página web compilada
  instalar\                   scripts de la VM (pasos 1 a 4)
  .env.example                plantilla de configuración
  LEEME-INSTALACION.md        esta guía
```

Copie el zip a la VM y descomprímalo en `C:\`, de modo que quede `C:\FacturacionWeb\`.

Scripts en `C:\FacturacionWeb\instalar\` (en el proyecto, en [`deploy/windows/`](deploy/windows)):

| Paso | Archivo | Qué hace |
|---|---|---|
| 1 | `1-crear-base.ps1` | Crea el usuario y la base en PostgreSQL y genera `C:\FacturacionWeb\.env` con claves aleatorias |
| 2 | `2-instalar-servicio.bat` | Registra `FacturacionWebBackend.exe` como servicio de Windows (también sirve para actualizar) |
| 3 | `3-configurar-iis.ps1` | IIS + URL Rewrite + ARR, sitio con el dominio, redirección a HTTPS, firewall |
| 4 | `4-programar-respaldo.ps1` | Tarea diaria con `respaldo-postgres.ps1` (pg_dump, retención, copia opcional a Blob) |

## 1. Crear la VM en Azure

* **Imagen:** Windows Server 2022 Datacenter (Azure Edition). **Tamaño:** `Standard_B2ms`
  (2 vCPU, 8 GB) para empezar; `D2s_v5` si hay muchas empresas.
* **Discos:** disco del SO Premium SSD + **un disco de datos aparte** (Premium SSD, 64–128 GB)
  para PostgreSQL y los respaldos. Al ser un disco administrado, los datos no se pierden si la VM
  se reinicia, se apaga o se cambia de tamaño. En la VM: *Administración de discos* → inicializar
  → letra `F:`.
* **IP pública estática** y un nombre DNS (registro A de `facturas.suempresa.com` hacia esa IP).
* **Grupo de seguridad de red (NSG):**
  * Permitir 80 y 443 desde *Any*.
  * RDP (3389) **solo desde la IP de la oficina**, o mejor sin RDP público y usar Azure Bastion /
    *Just-in-time access*.
  * No abrir 5432 ni 8000.
* **Copias de la VM:** activar *Azure Backup* (directiva diaria). Es independiente del pg_dump.
* Zona horaria de Windows: `(UTC-05:00) Bogotá, Lima, Quito` (afecta las fechas de los
  respaldos y los logs).

## 2. PostgreSQL 16

1. Instalador de EDB (https://www.postgresql.org/download/windows/), PostgreSQL 16, 64 bits.
   * **Data Directory:** `F:\PostgreSQL\16\data` (en el disco de datos).
   * Clave del usuario `postgres`: guárdela en un gestor de claves.
   * Puerto 5432. Stack Builder no hace falta.
2. En `F:\PostgreSQL\16\data\postgresql.conf` deje `listen_addresses = 'localhost'` y reinicie el
   servicio `postgresql-x64-16`. Así la base no queda expuesta, aunque el NSG se abra por error.
3. Descomprima el paquete en `C:\FacturacionWeb\` (paso 0).
4. PowerShell **como Administrador**:

```powershell
cd C:\FacturacionWeb\instalar
powershell -ExecutionPolicy Bypass -File .\1-crear-base.ps1
```

Pide la clave de `postgres`. Crea el usuario `appfacturas` y la base `app_facturas`, y escribe
`C:\FacturacionWeb\.env`. Ese archivo tiene la clave de la base y el `SECRET_KEY`, y solo lo pueden leer
Administradores y SYSTEM. No lo comparta ni lo suba a git. Si ya existe, el script no lo toca
(use `-Force` para regenerarlo: crea una copia `.bak`).

## 3. Backend como servicio de Windows

Doble clic en `instalar\2-instalar-servicio.bat` (pide permisos de administrador). Hace esto:

* registra `FacturacionWebBackend.exe` como servicio **FacturacionWebBackend**, con arranque
  automático retrasado;
* lo hace dependiente de `postgresql-x64-16` y lo reinicia solo si se cae;
* lo inicia y prueba `http://127.0.0.1:8000/api/health`.

Las tablas se crean solas al arrancar.

* Log: `C:\FacturacionWeb\logs\backend.log` (rota cada 10 MB, guarda 10 archivos).
* Probar en consola (con el servicio detenido): `C:\FacturacionWeb\FacturacionWebBackend.exe consola`.
* Administrar: `services.msc`, o `net stop FacturacionWebBackend` / `net start FacturacionWebBackend`.

## 4. IIS con HTTPS

```powershell
powershell -ExecutionPolicy Bypass -File .\3-configurar-iis.ps1 -Dominio facturas.suempresa.com
# Opcional: /admin (superadministrador) solo desde la IP pública de la oficina
powershell -ExecutionPolicy Bypass -File .\3-configurar-iis.ps1 -Dominio facturas.suempresa.com -AdminIPs "181.1.2.3"
```

Instala IIS, URL Rewrite y ARR y crea el sitio **FacturacionWeb** en `C:\inetpub\facturacion`,
que solo contiene el `web.config` del proxy. También redirige HTTP a HTTPS, envía
`X-Forwarded-Proto`/`X-Forwarded-For` al backend y abre 80/443 en el firewall de Windows.

**Certificado:** descargue win-acme (https://www.win-acme.com) en `C:\win-acme`, ejecute
`wacs.exe` como Administrador y elija **N: Create certificate (default settings)** → sitio
*FacturacionWeb*. win-acme agrega el enlace 443 y una tarea que lo renueva sola. Pruebe
`https://facturas.suempresa.com/api/health`.

## 5. Respaldos

```powershell
powershell -ExecutionPolicy Bypass -File .\4-programar-respaldo.ps1 -Destino "F:\Respaldos\postgres" -Dias 15
Start-ScheduledTask -TaskName "Respaldo Facturacion Web"     # probar ya
Get-Content F:\Respaldos\postgres\respaldo.log -Tail 5
```

* Hace un `pg_dump` diario a las 2:00 de toda la base (todas las empresas) y conserva 15 días.
* **Copia fuera de la VM (recomendado):**
  1. Cree una cuenta de almacenamiento con un contenedor privado `respaldos`.
  2. Genere un **SAS del contenedor** con permisos *Create + Write*, con vencimiento largo.
  3. Agréguelo a `C:\FacturacionWeb\.env`:
     `BACKUP_AZURE_SAS_URL=https://<cuenta>.blob.core.windows.net/respaldos?sv=...`
  4. Active en la cuenta una *directiva de administración del ciclo de vida* para borrar los
     respaldos viejos (por ejemplo, de más de 60 días).
* Además, *Azure Backup* de la VM (paso 1) guarda una copia completa de los discos.

**Restaurar** un respaldo (detenga primero el backend):

```powershell
net stop FacturacionWebBackend
& "C:\Program Files\PostgreSQL\16\bin\pg_restore.exe" -h 127.0.0.1 -U postgres -d app_facturas --clean --if-exists --no-owner --role=appfacturas F:\Respaldos\postgres\app_facturas_AAAAMMDD_HHMMSS.dump
net start FacturacionWebBackend
```

Para probar un respaldo sin tocar la base real, restáurelo en una base nueva
(`createdb -U postgres -O appfacturas prueba_restauracion`) y revísela.

## 6. Primer arranque: superadministrador y empresas

```powershell
cd C:\FacturacionWeb
.\FacturacionWebBackend.exe cli create-superadmin soporte
```

Luego en `https://<dominio>/admin`:

1. Cree la empresa: código, nombre y primer administrador.
2. Pulse **Generar clave** para el migrador de esa empresa.

La web de la empresa queda en `https://<dominio>/<código>/`. Como administrador de la empresa,
entre a **Usuarios** y configure cada vendedor:

* su usuario de facturación de SAI (FATIPDOC): con él se graban en SAI sus facturas y pedidos,
  y sus tipos de documento quedan por defecto;
* su vendedor de SAI;
* su bodega;
* su lista de precios (fija o "según el nivel del cliente");
* si solo ve sus clientes.

Los vendedores se administran en **Vendedores**: los que se crean o cambian en la web los graba el
migrador en `VENDEDOR` de SAI en su siguiente ciclo (si tiene activa la sincronización de vendedores),
y los que se crean o cambian en SAI llegan a la web.

## 7. Migrador en cada cliente (equipo donde está SAI)

1. Copie la carpeta `migrador\` y ejecute `instalar.bat`.
2. En `http://127.0.0.1:8790`:
   * **URL del backend:** `https://<dominio>`.
   * **API key:** la clave que se generó en `/admin` para esa empresa.
   * Active *Pedidos web → SAI*, *Vendedores*, *Sucursales*, *Cartera* y *Usuarios de facturación*.
   * **Probar conexión** debe mostrar el código de esa empresa.
3. Tras el primer ciclo (ya subieron vendedores, usuarios de facturación, tipos y bodegas), en la
   web de la empresa → **Usuarios** asigne a cada usuario su usuario de facturación de SAI
   (`FATIPDOC`): de él salen su tipo de factura (`PREFIJO`), de pedido (`TIPO_PE`), bodega y sucursal.

El migrador solo hace conexiones de salida por HTTPS: el cliente no necesita abrir puertos.

Cada ciclo va en este orden:

1. Catálogos: clientes, ítems, formas de pago, vendedores, sucursales y cartera.
2. Existencias.
3. **Pedidos** (PEDIDOE/PEDIDOD).
4. **Facturas** (OE/OEDET/PAGOS). Si la factura viene de un pedido, también actualiza
   PEDIDOD.QTYSHIP/ESTADO, PEDIDOE.PONUMBER/ESTADO y PEDFACT.

## 8. Actualizar a una versión nueva

1. Compile el paquete nuevo con `compilar.bat`.
2. En la VM: `net stop FacturacionWebBackend`.
3. Reemplace `FacturacionWebBackend.exe`, `_internal\`, `web\` e `instalar\` con los del zip
   nuevo. **No borre** `.env` ni `logs\`.
4. Ejecute otra vez `instalar\2-instalar-servicio.bat`. Las tablas y columnas nuevas se crean solas.

Antes de actualizar, ejecute el respaldo a mano (`Start-ScheduledTask -TaskName "Respaldo Facturacion Web"`).

## 9. Traer los datos desde Neon / Vercel (una sola vez)

1. Detenga los migradores y avise que no se use la web de Vercel, para no perder cambios.
2. En la VM, antes de crear empresas en `/admin`:

```powershell
cd C:\FacturacionWeb\instalar
powershell -ExecutionPolicy Bypass -File .\5-traer-datos-neon.ps1
```

3. En cada migrador cambie la URL del backend por `https://<dominio>`. La clave es la misma.

En Neon **solo lee**. No reemplaza la base local si ya tiene empresas. La versión de PostgreSQL de la VM
debe ser igual o mayor que la de Neon.

## Dónde mirar si algo falla

| Qué | Dónde |
|---|---|
| Backend | `C:\FacturacionWeb\logs\backend.log`, Visor de eventos → Aplicación |
| IIS | `C:\inetpub\logs\LogFiles\W3SVC*`; un 502 significa que el servicio del backend está detenido |
| PostgreSQL | `F:\PostgreSQL\16\data\log\` |
| Respaldos | `F:\Respaldos\postgres\respaldo.log` |
| Migrador (cliente) | `migrador\migrador.log` y su formulario `http://127.0.0.1:8790` |

> El `Dockerfile` de la raíz queda como alternativa (App Service con contenedor); para la VM no
> se usa.
