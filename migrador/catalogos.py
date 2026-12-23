"""Firebird -> nube: clientes (CUST), ítems (ITEM) y formas de pago (FOR_PAGO).

Cada catálogo se lee completo y se envía a la API, que inserta o actualiza por la
llave natural (ID_N, ITEM, CONCEPTO). Si el contenido no cambió desde el último
envío exitoso (hash), no se vuelve a enviar.
"""
import hashlib
import json
import time

import auditoria
import inventario
from api_nube import NubeClient, NubeError
from config import PRICE_LISTS
from firebird import Schema, text

DIR = "firebird->nube"


def _truthy(value) -> bool:
    return str(value or "").strip().upper() in ("TRUE", "S", "SI", "1", "T")


def nombre_tercero(company, company_ext) -> str:
    """COMPANY (35 caracteres) es el nombre. COMPANY_EXTENDIDO (80) a veces es el nombre completo
    cuando COMPANY quedó cortado ("...APRENDIZAJE SE" -> "...APRENDIZAJE SENA") y otras veces un
    alias ("CIAT", "y/o CONTADO"): solo se usa en el primer caso."""
    base = " ".join(text(company).split())
    ext = " ".join(text(company_ext).split())
    if ext and len(ext) > len(base) and ext.upper().startswith(base.upper()):
        return ext
    return base or ext


def _col(schema: Schema, table: str, *candidates: str) -> str:
    """Columna opcional (los esquemas de SAI varían por versión): si no existe se lee NULL."""
    return schema.first(table, *candidates) or "NULL"


def leer_clientes(cur, m: dict) -> tuple[list[dict], int]:
    schema = Schema(cur)
    nivel = _col(schema, "CUST", "NIVEL", "NIVELPRECIO", "LISTA_PRECIO")   # lista de precios 1-6
    vend = _col(schema, "CUST", "IDVEND", "ID_VEND", "SALESMAN")
    terms = _col(schema, "CUST", "TERMS", "CONCEPTO", "FORMA_PAGO")       # forma de pago (FOR_PAGO.CONCEPTO)
    cupo = _col(schema, "CUST", "CREDITLMT", "CREDITLIMIT", "CUPO")        # límite de crédito (0 = sin límite)
    cur.execute(f"SELECT ID_N, COMPANY, COMPANY_EXTENDIDO, EMAIL, PHONE1, ADDR1, CITY, CLIENTE, INACTIVO, "
                f"{nivel}, {vend}, {terms}, {cupo} FROM CUST")
    rows, omitidos = [], 0
    for (id_n, company, company_ext, email, phone, addr, city, cliente, inactivo,
         nivel_v, vend_v, terms_v, cupo_v) in cur.fetchall():
        ident = text(id_n)
        if not ident:
            omitidos += 1
            continue
        if m.get("solo_clientes", True) and not _truthy(cliente):
            continue
        name = nombre_tercero(company, company_ext) or ident
        address = ", ".join(p for p in (text(addr), text(city)) if p)
        rows.append({
            "identification": ident[:30],
            "name": name[:200],
            "email": text(email)[:150] or None,
            "phone": text(phone)[:50] or None,
            "address": address[:250] or None,
            "price_level": text(nivel_v)[:10] or None,
            "salesman_code": _int(vend_v),
            "payment_method_code": text(terms_v)[:20] or None,
            "credit_limit": round(max(float(cupo_v or 0), 0), 2),
            "is_active": not _truthy(inactivo),
        })
    return rows, omitidos


def _int(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def leer_items(cur, m: dict) -> tuple[list[dict], int]:
    campo = m.get("campo_precio", "PRICE")
    if campo not in [c for c, _ in PRICE_LISTS]:  # el nombre de columna va en el SQL: solo valores conocidos
        raise ValueError(f"Campo de precio inválido: {campo}")
    # Todas las listas de precio (PRICE..PRICE5): en pedidos el precio sale de la lista del
    # vendedor o del nivel del cliente y no se puede cambiar
    schema = Schema(cur)
    listas = [(c, n) for c, n in PRICE_LISTS if schema.has("ITEM", c)]
    extra = "".join(f", I.{c}" for c, _ in listas)
    # SYS.MOSTRARSOLOFACTURABLES = 'S': la consulta de ítems de SAI solo muestra los que tienen FACTURABLE = 'S'
    solo_facturables = False
    if schema.has("ITEM", "FACTURABLE") and schema.has("SYS", "MOSTRARSOLOFACTURABLES"):
        cur.execute("SELECT FIRST 1 MOSTRARSOLOFACTURABLES FROM SYS")
        fila = cur.fetchone()
        solo_facturables = bool(fila) and text(fila[0]).upper() == "S"
    facturable = "I.FACTURABLE" if solo_facturables else "'S'"
    cur.execute(f"""
        SELECT I.ITEM, I.DESCRIPCION, I.ACTIVO, T.RATE, I.{campo}, I.TIPO, {facturable}{extra}
        FROM ITEM I LEFT JOIN TAXAUTH T ON T.CODIGO = I.IVA
    """)
    rows, omitidos = [], 0
    for code, desc, activo, rate, precio, tipo, fact, *precios in cur.fetchall():
        code = text(code)
        if not code:
            omitidos += 1
            continue
        rows.append({
            "code": code[:30],
            "name": (text(desc) or code)[:200],
            # Precio de venta que la web propone al facturar (el vendedor lo puede cambiar)
            "unit_price": max(round(float(precio or 0), 2), 0),
            "price_lists": [{"code": c, "name": n, "price": max(round(float(v or 0), 2), 0)}
                            for (c, n), v in zip(listas, precios)],
            "is_inventory": text(tipo).upper() == "I",  # maneja existencias (no es servicio)
            "tax_rate": min(max(round(float(rate or 0), 2), 0), 100),
            "is_active": (activo is None or _truthy(activo)) and text(fact).upper() == "S",
        })
    return rows, omitidos


def leer_formas_pago(cur, m: dict) -> tuple[list[dict], int]:
    """Todas las formas de pago activas. Las de clase crédito (CR) se usan en la web como
    "forma de pago del saldo"; las demás (efectivo, tarjeta, banco...) para registrar pagos."""
    credito = {str(c).strip().upper() for c in m.get("clases_credito", ["CR"]) if str(c).strip()}
    cur.execute("SELECT CONCEPTO, DESCRIPCION, CLASE, ESTADO, DIAS FROM FOR_PAGO WHERE NUM_CUOTA = 1 ORDER BY CONCEPTO")
    rows = []
    for concepto, desc, clase, estado, dias in cur.fetchall():
        rows.append({
            "code": str(concepto),
            "name": (text(desc) or f"Forma {concepto}")[:100],
            "kind": "credit" if text(clase).upper() in credito else "cash",
            "days": max(int(dias or 0), 0),
            "is_active": text(estado).upper() in ("", "S"),
        })
    return rows, 0


def leer_sucursales(cur, m: dict) -> tuple[list[dict], int]:
    """Sucursales / direcciones de envío del cliente (SHIPTO): PEDIDOE.SUCCLIENTE y OE.SHIPTO."""
    schema = Schema(cur)
    if not schema.has_table("SHIPTO"):
        return [], 0
    nombre = _col(schema, "SHIPTO", "COMPANY", "NOMBRE")
    dire = _col(schema, "SHIPTO", "ADDR1", "DIRECCION")
    tel = _col(schema, "SHIPTO", "PHONE1", "TELEFONO")
    ciudad = _col(schema, "SHIPTO", "CITY", "CIUDAD")
    estado = _col(schema, "SHIPTO", "ESTADO", "INACTIVO")
    cur.execute(f"SELECT ID_N, SUCCLIENTE, {nombre}, {dire}, {tel}, {ciudad}, {estado} FROM SHIPTO")
    rows, omitidos = [], 0
    for id_n, suc, name, addr, phone, city, est in cur.fetchall():
        code = _int(suc)
        if not text(id_n) or code is None or code < 0:
            omitidos += 1
            continue
        est = text(est).upper()
        rows.append({
            "identification": text(id_n)[:30], "code": code,
            "name": text(name)[:200] or None, "address": text(addr)[:250] or None,
            "phone": text(phone)[:50] or None, "city": text(city)[:100] or None,
            # ESTADO: A/S/activo; INACTIVO: S/True = inactiva
            "is_active": est in ("", "A", "S", "ACTIVO", "ACTIVA", "FALSE", "N", "0") if estado != "INACTIVO"
            else not _truthy(est),
        })
    return rows, omitidos


def leer_vendedores(cur, m: dict) -> tuple[list[dict], int]:
    """Vendedores de SAI (CUST.IDVEND / OE.SALESMAN): se asignan a los usuarios de la web."""
    schema = Schema(cur)
    tabla = next((t for t in ("VENDEDOR", "VENDEDORES", "SALESMAN") if schema.has_table(t)), None)
    if tabla is None:
        return [], 0
    codigo = schema.first(tabla, "IDVEND", "ID_VEND", "CODIGO", "ID")
    nombre = schema.first(tabla, "NOMBRE", "NAME", "DESCRIPCION", "COMPANY")
    if not codigo or not nombre:
        return [], 0
    tel = _col(schema, tabla, "TELEFONO", "PHONE1", "CELULAR")
    idn = _col(schema, tabla, "ID_N")
    activo = schema.first(tabla, "ACTIVO", "ESTADO", "INACTIVO")
    cur.execute(f"SELECT {codigo}, {nombre}, {tel}, {activo or 'NULL'}, {idn} FROM {tabla}")
    rows, omitidos = [], 0
    for code, name, phone, act, id_n in cur.fetchall():
        code = _int(code)
        if code is None:
            omitidos += 1
            continue
        if activo == "INACTIVO":
            is_active = not _truthy(act)
        else:
            is_active = act is None or text(act).upper() in ("", "S", "A", "TRUE", "1", "T", "ACTIVO")
        rows.append({"code": code, "name": (text(name) or f"Vendedor {code}")[:150],
                     "phone": text(phone)[:50] or None, "identification": text(id_n)[:30] or None,
                     "is_active": is_active})
    return rows, omitidos


def leer_usuarios_facturacion(cur, m: dict) -> tuple[list[dict], int]:
    """FATIPDOC: usuarios de facturación de SAI (activos) para asociarlos a los usuarios web."""
    schema = Schema(cur)
    if not schema.has_table("FATIPDOC"):
        return [], 0
    nombre = _col(schema, "FATIPDOC", "USUNOM")
    tipo_pe = _col(schema, "FATIPDOC", "TIPO_PE")
    estado = _col(schema, "FATIPDOC", "ESTADO")
    cur.execute(f"SELECT ID_USUARIO, {nombre}, PREFIJO, {tipo_pe}, BODEGA, ID_SUCURSAL, {estado} FROM FATIPDOC")
    rows, vistos = [], set()
    for uid, nom, prefijo, pe, bodega, suc, est in cur.fetchall():
        code = text(uid)[:10]
        if not code or code in vistos or text(est).upper() == "N":
            continue
        vistos.add(code)
        pe = text(pe)[:5]
        nom = text(nom)
        rows.append({
            "code": code,
            # USUNOM a veces repite el código: entonces se muestra el tipo de factura
            "name": (nom if nom and nom != code else f"Usuario {code}")[:150],
            "invoice_type": text(prefijo)[:5] or None,
            "order_type": pe if pe and pe.upper() != "N" else None,
            "warehouse": text(bodega)[:10] or None,
            "branch": _int(suc),
        })
    return sorted(rows, key=lambda r: r["code"]), 0


def leer_empresa(cur, m: dict) -> tuple[list[dict], int]:
    """SYS: datos de la empresa (nombre, NIT, dirección...) para mostrarlos en la web."""
    schema = Schema(cur)
    if not schema.has_table("SYS"):
        return [], 0
    cols = {"name": "COMPANY", "nit": "FEDID", "id_n": "ID_N", "address": "ADDRESS1", "city": "CITY",
            "phone": "PHONE", "email": "EMAIL"}
    sel = [c for c in cols.values() if schema.has("SYS", c)]
    if not sel:
        return [], 0
    cur.execute(f"SELECT FIRST 1 {', '.join(sel)} FROM SYS")
    row = cur.fetchone()
    if not row:
        return [], 0
    v = {c: text(x) for c, x in zip(sel, row)}
    return [{
        "name": v.get("COMPANY") or None,
        "nit": v.get("FEDID") or v.get("ID_N") or None,
        "address": v.get("ADDRESS1") or None,
        "city": v.get("CITY") or None,
        "phone": v.get("PHONE") or None,
        "email": v.get("EMAIL") or None,
    }], 0


def leer_tipos_documento(cur, m: dict) -> tuple[list[dict], int]:
    """Tipos de TIPDOC que se pueden elegir en la web: TIPO = 'FA' (facturas) y 'PE' (pedidos).
    Los configurados en este formulario quedan como tipo por defecto."""
    defecto = {"invoice": str(m.get("tipo_documento") or "").strip(), "order": str(m.get("tipo_pedido") or "").strip()}
    cur.execute("SELECT CLASE, MAX(DESCRIPCION), TIPO FROM TIPDOC WHERE TIPO IN ('FA', 'PE') GROUP BY CLASE, TIPO")
    rows, vistos = [], set()
    for clase, desc, tipo in sorted(cur.fetchall(), key=lambda r: (text(r[2]), text(r[0]))):
        code = text(clase)[:5]
        if not code or code in vistos:
            continue
        vistos.add(code)
        kind = "invoice" if text(tipo).upper() == "FA" else "order"
        rows.append({"code": code, "name": (text(desc) or code)[:150], "kind": kind, "is_default": code == defecto[kind]})
    return rows, 0


_BODEGAS_CACHE: dict = {}
BODEGAS_CADA = 6 * 3600  # las bodegas casi no cambian: se leen de SAI cada 6 horas


def leer_bodegas(cur, m: dict) -> tuple[list[dict], int]:
    """Bodegas de SAI: tabla de bodegas si existe; si no, las usadas en el kardex (ITEMACT.LOCATION)
    y en FATIPDOC.BODEGA. La configurada en este formulario queda como bodega por defecto."""
    defecto = str(m.get("bodega_default") or "").strip()
    cache = _BODEGAS_CACHE.get("rows")
    if cache is None or time.time() - _BODEGAS_CACHE.get("at", 0) > BODEGAS_CADA:
        schema = Schema(cur)
        nombres: dict[str, str] = {}
        tabla = next((t for t in ("LOC", "BODEGAS", "BODEGA", "LOCATIONS") if schema.has_table(t)), None)
        codigo = schema.first(tabla, "LOCALIZACION", "BODEGA", "LOCATION", "CODIGO", "ID_BODEGA") if tabla else None
        if tabla and codigo:
            nombre = schema.first(tabla, "DESCRIPCION", "NOMBRE", "DESCRIP", "NAME")
            cur.execute(f"SELECT {codigo}, {nombre or 'NULL'} FROM {tabla}")
            nombres = {text(c)[:10]: text(n) for c, n in cur.fetchall() if text(c)}
            for c in inventario.bodegas_inactivas(cur, schema) if tabla == "LOC" else ():
                nombres.pop(c[:10], None)
        else:
            cur.execute("SELECT DISTINCT LOCATION FROM ITEMACT WHERE LOCATION IS NOT NULL")
            nombres = {text(c)[:10]: "" for (c,) in cur.fetchall() if text(c)}
            if schema.has_table("FATIPDOC"):
                cur.execute("SELECT DISTINCT BODEGA FROM FATIPDOC WHERE BODEGA IS NOT NULL")
                nombres.update({text(c)[:10]: "" for (c,) in cur.fetchall() if text(c) and text(c)[:10] not in nombres})
        cache = sorted(nombres.items())
        _BODEGAS_CACHE.update(rows=cache, at=time.time())
    rows = [{"code": c, "name": (n or f"Bodega {c}")[:150], "is_default": c == defecto} for c, n in cache]
    if defecto and not any(r["is_default"] for r in rows):
        rows.append({"code": defecto[:10], "name": f"Bodega {defecto}", "is_default": True})
    return rows, 0


def leer_cartera(cur, m: dict) -> tuple[list[dict], int]:
    """Saldos de cartera por documento y cuota (CARPRO en cuentas tipo CC), como la consulta de
    cartera de la app de pedidos: se muestra al hacer el pedido."""
    schema = Schema(cur)
    shipto = schema.first("CARPRO", "SHIPTO") or "0"
    cur.execute(f"""
        SELECT C.ID_N, C.CRUCE, C.INVC, C.CUOTA, {shipto}, MIN(C.FECHA), MAX(C.DUEDATE),
               SUM(COALESCE(C.DEBIT, 0) - COALESCE(C.CREDIT, 0))
        FROM CARPRO C JOIN ACCT A ON A.ACCT = C.ACCT
        WHERE A.TPOAPLCCION = 'CC'
        GROUP BY C.ID_N, C.CRUCE, C.INVC, C.CUOTA, {shipto}
        HAVING ABS(SUM(COALESCE(C.DEBIT, 0) - COALESCE(C.CREDIT, 0))) >= 0.01
    """)
    rows, omitidos = [], 0
    for id_n, cruce, invc, cuota, suc, fecha, vence, saldo in cur.fetchall():
        if not text(id_n) or invc is None:
            omitidos += 1
            continue
        rows.append({
            "identification": text(id_n)[:30], "doc_type": (text(cruce) or "-")[:10],
            "doc_number": str(text(invc))[:20], "installment": _int(cuota) or 1, "branch_code": _int(suc) or 0,
            "issue_date": fecha.date() if hasattr(fecha, "date") else fecha,
            "due_date": vence.date() if hasattr(vence, "date") else vence,
            "balance": round(float(saldo or 0), 2),
        })
    return rows, omitidos


CATALOGOS = [
    # (clave config/auditoría, tabla, lector, endpoint de la API)
    ("empresa", "SYS", leer_empresa, "company"),
    ("clientes", "CUST", leer_clientes, "third-parties"),
    ("items", "ITEM", leer_items, "items"),
    ("formas_pago", "FOR_PAGO", leer_formas_pago, "payment-methods"),
    # Para pedidos (después de clientes: se enlazan por ID_N)
    ("vendedores", "VENDEDOR", leer_vendedores, "salesmen"),
    ("sucursales", "SHIPTO", leer_sucursales, "branches"),
    ("cartera", "CARPRO", leer_cartera, "receivables"),
    # Para elegir en los formularios de pedido y factura
    ("tipos_documento", "TIPDOC", leer_tipos_documento, "document-types"),
    ("bodegas", "BODEGAS", leer_bodegas, "warehouses"),
    ("usuarios_facturacion", "FATIPDOC", leer_usuarios_facturacion, "billing-users"),
]


def sincronizar(fb_conn, nube: NubeClient, m: dict, ciclo_id: int, forzar: bool = False, destino: str = "") -> dict:
    """Retorna {clave: {"enviados", "nuevos", "actualizados"} | "sin cambios" | "error"}."""
    resultado = {}
    cur = fb_conn.cursor()
    for clave, tabla, lector, endpoint in CATALOGOS:
        if not m.get(clave, True):
            continue
        try:
            rows, omitidos = lector(cur, m)
            fb_conn.commit()  # cierra la transacción de lectura

            firma = hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()
            # El último envío se recuerda por destino: un esquema o URL nuevos reciben todo
            if not forzar and firma == auditoria.get_estado(f"hash:{destino}:{clave}"):
                resultado[clave] = "sin cambios"
                continue

            res = nube.receivables(rows) if endpoint == "receivables" else nube.upsert(endpoint, rows)
            auditoria.set_estado(f"hash:{destino}:{clave}", firma)
            if endpoint == "receivables":
                msg = f"{res['received']} saldos leídos de {tabla}: {res['created']} cargados"
            else:
                msg = (f"{res['received']} leídos de {tabla}: {res['created']} nuevos, "
                       f"{res['updated']} actualizados, {res['unchanged']} sin cambios")
            if res.get("not_found"):
                msg += f" ({res['not_found']} de terceros que no están en la web)"
            if omitidos:
                msg += f" ({omitidos} omitidos por no tener código)"
            auditoria.evento(clave, "ok", msg, ciclo_id=ciclo_id, direccion=DIR)
            resultado[clave] = {"enviados": res["received"], "nuevos": res["created"], "actualizados": res["updated"]}
        except NubeError as e:
            fb_conn.rollback()
            auditoria.evento(clave, "error", f"No se pudo enviar {tabla} a la nube: {e}", ciclo_id=ciclo_id, direccion=DIR)
            resultado[clave] = "error"
        except Exception as e:
            fb_conn.rollback()
            auditoria.evento(clave, "error", f"Error leyendo {tabla}: {e}", ciclo_id=ciclo_id, direccion=DIR)
            resultado[clave] = "error"
    return resultado
