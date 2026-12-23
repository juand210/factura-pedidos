# Migrador SAI ⇄ Facturación web

Servicio de Windows que se instala en el **servidor local donde está Firebird (SAI)**
y se comunica con el backend en la nube por HTTPS. No necesita abrir puertos: es el
migrador el que llama a la nube.

| Dirección | Firebird (SAI) | Web (nube) |
|---|---|---|
| SAI → web | `CUST` (clientes) | terceros (`/api/sync/third-parties`) |
| SAI → web | `ITEM`: precio de venta parametrizado (`PRICE` por defecto) + `TAXAUTH` para el % de IVA | ítems (`/api/sync/items`) |
| SAI → web | `FOR_PAGO` (clase `CR` = crédito, con sus días) | métodos de pago (`/api/sync/payment-methods`) |
| SAI → web | `ITEMACT`: disponible por bodega = existencia − remisión − reserva, sin bodegas inactivas (cada 20 s, solo cambios) | `items.stock` (`/api/sync/stock`) |
| web → SAI | `OE` / `OEDET` / `PAGOS` (+ `ITEMACT`, `TIPDOC`; cartera con `OE_ACTUALIZAR_CARTERA`) | facturas (`/api/sync/invoices/*`) |

## Descarga

Paquete listo para instalar: **`migrador-instalar.zip`** (en la raíz de este repositorio). Si el
repositorio es privado hay que iniciar sesión en GitHub para descargarlo. Para regenerarlo después
de cambiar el código: `python empaquetar.py`.

## Instalación (un clic)

1. Descomprimir `migrador-instalar.zip` en una carpeta fija del servidor de SAI (p.ej.
   `C:\Migrador`; no en Descargas ni el escritorio, el servicio queda apuntando a esa ruta).
2. Doble clic en **`instalar.bat`** (pide permisos de administrador). El instalador:
   - busca Python 3.10+ de 64 bits (si no hay, intenta instalar Python 3.12 con `winget`),
   - crea el entorno `.venv` e instala `fdb` y `pywin32`,
   - registra el servicio **MigradorFacturasSAI** con inicio automático (retrasado, para
     esperar a Firebird) y reinicio automático si falla,
   - lo inicia y abre el formulario http://127.0.0.1:8790.
3. En el formulario, pestaña **Base de datos**: ruta del `.FDB`, usuario/clave de Firebird,
   URL del backend y la **API key** (la clave de la empresa, generada en `/admin` → Generar clave). Usar
   **Probar conexión** en ambos y **Guardar**. El primer ciclo arranca de inmediato.

Desinstalar: `desinstalar.bat` (conserva `config.json` y la auditoría).
Pruebas sin servicio: `consola.bat` (no usar con el servicio iniciado: comparten el puerto).

Otros modos (desde la carpeta, con `.venv\Scripts\python.exe servicio.py ...`):
`consola`, `una-vez` (un ciclo y termina), `simular` (un ciclo sin grabar facturas).

## Formulario local (http://127.0.0.1:8790)

* **Base de datos**: parametrización de Firebird, de la nube y de la migración (tipo de
  factura de `TIPDOC`, qué se sincroniza, clases de pago a crédito…). Los tipos de factura
  se cargan de Firebird al probar la conexión.

La **forma de pago del saldo** no se configura aquí: se suben todas las formas de pago y el
vendedor la elige en la web. El **precio de venta** del ítem es el campo de `ITEM` elegido en
"Precio de venta del ítem" (`PRICE` por defecto); en la web se propone y se puede cambiar.
* **Auditoría**: cada ciclo y cada factura/catálogo migrado, con filtros por categoría,
  resultado, fechas y texto. Botón **Ejecutar ahora** para un ciclo manual.

Seguridad: solo escucha en `127.0.0.1`; las claves se guardan cifradas con **DPAPI** de
Windows (el `config.json` copiado a otro equipo no sirve); el formulario no devuelve
claves guardadas; las peticiones de otros sitios web se rechazan.

## Ambiente (esquema) de destino

El migrador no elige el esquema: escribe en el que tenga configurado el backend al que apunta
(`DB_SCHEMA`). **Probar conexión** muestra cuál es. Lo que ya envió (catálogos, existencias) se
recuerda **por destino** (URL + esquema): si el backend pasa de `pruebas` a `prod`, o se cambia la
URL, el migrador lo detecta, lo registra en la auditoría y envía todo completo.

## Vendedores y usuarios de facturación

* `VENDEDOR` ↔ web (check *Vendedores*): al inicio de cada ciclo se graban en SAI los vendedores
  creados o modificados en la web (si el `IDVEND` existe se actualizan nombre, teléfono, `ID_N` y
  `ACTIVO`; si no, se crea con empresa 1, sucursal 1 y el resto por defecto). Después se envía el
  catálogo de SAI a la web, así los cambios hechos en SAI también llegan.
* `FATIPDOC` → web: usuarios de facturación activos (`ID_USUARIO`, `PREFIJO`, `TIPO_PE`, `BODEGA`,
  `ID_SUCURSAL`). Cada usuario web se asocia a uno; sus facturas y pedidos se graban con ese
  `ID_USUARIO` y su bodega, sucursal, dpto y centro de costo.

## Cómo se graban las facturas en SAI

Igual que una factura hecha en SAI (lógica tomada del sincronizador de app-pedidos,
verificada campo por campo contra facturas nativas):

* Tipo = el elegido en la factura web (por defecto el `PREFIJO` del usuario de facturación del
  usuario web; debe existir en `TIPDOC` con `TIPO = 'FA'`); número = `TIPDOC.CONSECUTIVO`
  (el próximo a usar), que se incrementa. Usuario, bodega y sucursal salen de `FATIPDOC` (del usuario de facturación del usuario web).
* **El tercero y los ítems deben existir y estar activos** en Firebird (no se crean). Si
  falta algo, la factura queda con error en la web y en la auditoría, y se reintenta en
  cada ciclo (el mismo error no se repite en la auditoría).
* Descuentos como SAI: `OEDET.EXTEND` = cantidad × precio, `DCT` = %, `VLR_DCT` = valor;
  `OE.SUBTOTAL` neto de descuento, `DESTOTAL`, `SALESTAX`, `TOTAL`.
* Precio: el digitado en la web (por defecto, el precio de venta del ítem que subió el migrador).
* `PAGOS`: una cuota por cada pago de contado registrado en la web (concepto = `CONCEPTO` de
  `FOR_PAGO`) + el **saldo no pagado** con la forma de pago a crédito elegida en la web. Si esa
  forma tiene varias cuotas en `FOR_PAGO` (p.ej. CREDITO DOS CUOTAS, 30% / 70%), el saldo se
  reparte igual que en SAI, cada cuota con sus días.
* **Cartera:** si alguna forma de pago de la factura tiene una cuenta (`FOR_PAGO.ACCT`) cuyo
  `ACCT.TPOAPLCCION` es `CC`, se ejecuta el procedimiento de SAI `OE_ACTUALIZAR_CARTERA(empresa,
  sucursal, tipo, número)` en la misma transacción: genera `CARPRO` desde `PAGOS` como SAI
  (anticipos, IVA bonificado, mandantes, redondeo).
* `OE.SHIPTO = 0` (sucursal del cliente por defecto). La sucursal del documento sale de
  `FATIPDOC` (o `TIPDOC`) del tipo de factura.
* `ITEMACT` (kardex) para los ítems de inventario.
* Quedan **sin contabilizar** (`POSTED = 'False'`, `PAGOS.CONTA = 'False'`), como en SAI.
* `OE.PONUMBER = "WEB<id>"`: si se cae la conexión después de grabar en Firebird, en el
  siguiente ciclo se detecta y no se duplica.
* Una vez en SAI, la factura **no se puede editar ni anular** en la web, ni anular sus pagos.

### Limitaciones

* Los **abonos registrados en la web después** de que la factura pasó a SAI no se migran
  (en SAI son recibos de caja); la web lo advierte al registrarlos.
* Las facturas anuladas en la web antes de migrar no se pasan a SAI.
* Los terceros e ítems borrados en SAI no se borran en la web (se recomienda inactivarlos).

## Archivos

| Archivo | Uso |
|---|---|
| `servicio.py` | Punto de entrada (servicio de Windows / consola) |
| `motor.py` | Ciclo de migración |
| `catalogos.py` | CUST / ITEM / FOR_PAGO → nube |
| `facturas.py` | Facturas → OE / OEDET / PAGOS |
| `firebird.py` | Conexión e inserción tolerante al esquema de SAI |
| `api_nube.py` | Cliente de la API `/api/sync` |
| `web.py`, `ui/index.html` | Formulario local |
| `auditoria.py` | Log de auditoría (`migrador.db`, SQLite) |
| `config.py` | `config.json` (claves cifradas con DPAPI) |
| `migrador.log` | Log técnico (rotativo, 5 × 5 MB) |

## Paquete compilado (sin Python)

`compilar.bat` (equipo de desarrollo) deja `build\MigradorSAI-AAAAMMDD.zip` con
`MigradorSAI.exe`, que lleva Python, `fdb` y `pywin32` adentro. En el equipo con SAI:

1. Extraer todo el .zip y doble clic en `INSTALAR.bat` (pide permisos de Administrador). Instala en
   `C:\MigradorSAI` como servicio `MigradorFacturasSAI`; si ya estaba instalado, lo actualiza donde esté y
   conserva la configuración y la auditoría.
2. La primera vez, configurarlo en `http://127.0.0.1:8790`. La guía para el cliente es `LEEME.txt`.

`consola.bat` lo ejecuta en una ventana para pruebas (`MigradorSAI.exe consola`).
