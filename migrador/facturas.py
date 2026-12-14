"""Nube -> Firebird: facturas de la web como facturas de SAI (OE / OEDET / PAGOS).

Mismo flujo que una factura hecha en SAI (ver sincronizador de app-pedidos):
  1. El tipo (migracion.tipo_documento) debe existir en TIPDOC; de FATIPDOC salen
     usuario, bodega, sucursal, dpto y centro de costo.
  2. El tercero (CUST) y los ítems (ITEM) deben existir y estar activos: no se crean.
  3. En UNA transacción: OE -> OEDET (+ OEDET_KITS) -> ITEMACT (kardex, opcional)
     -> PAGOS -> OE_ACTUALIZAR_CARTERA (si alguna forma de pago tiene cuenta tipo CC)
     -> TIPDOC.CONSECUTIVO + 1.
  4. Los pagos de la web van como cuotas de contado y cada forma de pago a crédito elegida
     en la web con su valor (en las cuotas de FOR_PAGO).
  5. OE.SHIPTO = 0 (sucursal del cliente por defecto); la sucursal del documento sale de
     FATIPDOC o, si no, de TIPDOC para ese tipo.

Factura de un pedido (cargado en la web desde un pedido ya sincronizado), como SAI al facturar
un pedido (memoryfactura.pas):
  - OE.TIPO_PEDIDO / PONUMBER = tipo y número del pedido, OCNUMERO, SHIPTO = sucursal del cliente.
  - OEDET.TIPO_PEDIDO / NUMERO_PEDIDO / DOC_RESPALDO / NUMERO_RESPALDO y NUMITEM = PEDIDOD.CONTEO.
  - PEDIDOD.QTYSHIP += lo facturado; ESTADO = PARCIAL o DESPACHADO. PEDIDOE.PONUMBER = número de la
    factura y ESTADO; PEDFACT (factura <-> pedido).

Idempotencia: la marca "[WEB <empresa> FV-...]" en COMMENTS (la empresa es el esquema de la web:
los números web se repiten entre empresas). Si ya existe, no se vuelve a crear.
"""
from datetime import datetime, timedelta

import auditoria
from api_nube import NubeClient, NubeError
from firebird import (
    FECHA_VACIA,
    FECHA_VACIA_PERIODO,
    PermanentError,
    Schema,
    clamp_smallint,
    fetch_one,
    insert,
    numero_a_letras,
    to_datetime,
)

DIR = "nube->firebird"
LOTE = 20
MAX_LOTES = 10  # hasta 200 facturas por ciclo


def _f(v) -> float:
    return float(v or 0)


def marca(numero_web: str, empresa: str = "") -> str:
    """Marca de idempotencia en COMMENTS. Lleva la empresa (esquema de la web): los números web
    (FV-000001, PW-000001) se repiten entre empresas y al volver a crear una empresa."""
    return f"[WEB {empresa} {numero_web}]" if empresa else f"[WEB {numero_web}]"


class InvoiceWriter:
    def __init__(self, cur, m: dict, empresa: str = ""):
        self.cur = cur
        self.m = m
        self.empresa = empresa  # esquema de la empresa en la web (va en la marca de idempotencia)
        self.schema = Schema(cur)
        self._cc_cache = {}

    # ── documento ─────────────────────────────────────────────────────────────
    def resolve_doc(self, tipo: str | None = None, usuario: str | None = None) -> dict:
        """usuario = usuario de facturación de SAI (FATIPDOC.ID_USUARIO) asociado al usuario web que
        hizo el documento: de él salen ID_USUARIO, bodega, sucursal, dpto y centro de costo. Sin
        usuario (o si ya no existe en FATIPDOC) se usa el que tenga ese tipo como PREFIJO / TIPO_PE."""
        tipo = str(tipo or self.m.get("tipo_documento") or "").strip()[:5]
        if not tipo or fetch_one(self.cur, "SELECT FIRST 1 CLASE FROM TIPDOC WHERE CLASE = ?", (tipo,)) is None:
            raise PermanentError(f"El tipo de documento '{tipo}' no existe en TIPDOC (revise la configuración)")
        cols = "ID_USUARIO, BODEGA, ID_SUCURSAL, DPTO, CCOST"
        usuario = str(usuario or "").strip()[:10]
        ftd = (usuario and fetch_one(self.cur, f"SELECT FIRST 1 {cols} FROM FATIPDOC WHERE ID_USUARIO = ?", (usuario,))) \
            or fetch_one(self.cur, f"SELECT FIRST 1 {cols} FROM FATIPDOC WHERE PREFIJO = ? OR TIPO_PE = ?", (tipo, tipo)) \
            or (None, None, None, None, None)
        sucursal = ftd[2]
        if sucursal is None:
            row = fetch_one(self.cur, "SELECT FIRST 1 S FROM TIPDOC WHERE CLASE = ? AND E = 1 ORDER BY S", (tipo,))
            sucursal = row[0] if row and row[0] is not None else 1
        return {
            "tipo": tipo,
            "usuario": (ftd[0] or self.m.get("usuario_default") or "ADMIN")[:10],
            "bodega": ftd[1] or self.m.get("bodega_default") or "01",
            "sucursal": sucursal,
            "dpto": ftd[3] or 0,   # 0 = cada línea usa el de su ítem
            "ccost": ftd[4] or 0,
        }

    def next_number(self, doc: dict, table: str = "OE") -> int:
        """TIPDOC.CONSECUTIVO es el próximo número a usar en SAI."""
        row = fetch_one(self.cur, "SELECT FIRST 1 CONSECUTIVO FROM TIPDOC WHERE CLASE = ? AND E = 1 AND S = ?",
                        (doc["tipo"], doc["sucursal"])) or \
            fetch_one(self.cur, "SELECT FIRST 1 CONSECUTIVO FROM TIPDOC WHERE CLASE = ?", (doc["tipo"],))
        number = int(row[0] or 1) if row else 1
        while fetch_one(self.cur, f"SELECT FIRST 1 1 FROM {table} WHERE ID_EMPRESA = 1 AND ID_SUCURSAL = ? AND TIPO = ? AND NUMBER = ?",
                        (doc["sucursal"], doc["tipo"], number)):
            number += 1
        return number

    # ── validaciones previas ──────────────────────────────────────────────────
    def check_masters(self, inv: dict) -> tuple[dict, dict]:
        faltantes = []
        nit = inv["third_party"]["identification"].strip()
        row = fetch_one(self.cur, "SELECT FIRST 1 ID_N, INACTIVO, ID_TIPOCARTERA, IDVEND FROM CUST WHERE ID_N = ?", (nit,))
        cust = {}
        if row is None:
            faltantes.append(f"el tercero {nit} no existe en CUST")
        elif str(row[1] or "N").upper() in ("S", "TRUE", "1"):
            faltantes.append(f"el tercero {nit} está INACTIVO en CUST")
        else:
            cust = {"tipo_cartera": row[2] or self.m.get("tipo_cartera_default") or "CC",
                    "vendedor": row[3] if row[3] is not None else 99}

        items = {}
        if not inv["details"]:
            faltantes.append("la factura no tiene detalle")
        for det in inv["details"]:
            code = det["item_code"].strip()
            if code in items:
                continue
            it = fetch_one(self.cur, """
                SELECT FIRST 1 I.COSTP, I.TIPO, I.KITLEVEL, I.DESCRIPCION, I.IVA, I.ACTIVO,
                       I.DEPTO, I.CCOSTO, I.RTFTIP, I.RTFITEM, I.RTFBASEMIN, T.AUTHORITY, T.RATE
                FROM ITEM I LEFT JOIN TAXAUTH T ON T.CODIGO = I.IVA
                WHERE I.ITEM = ?""", (code,))
            if it is None:
                faltantes.append(f"el ítem {code} no existe en ITEM")
                items[code] = None
                continue
            if str(it[5] or "TRUE").upper() in ("FALSE", "N", "0"):
                faltantes.append(f"el ítem {code} está INACTIVO en ITEM")
            items[code] = {
                "costp": _f(it[0]), "tipo": (it[1] or "").upper(),
                "kitlevel": int(str(it[2] or 0).strip() or 0), "descripcion": it[3] or det["description"],
                "iva": it[4] or 0, "dpto": it[6] or 0, "ccost": it[7] or 0,
                "rtftip": it[8] or "", "rtfitem": _f(it[9]), "rtfbasemin": _f(it[10]),
                "iva_nombre": it[11] or "", "iva_tasa": _f(it[12]),
            }
        if faltantes:
            raise PermanentError("; ".join(dict.fromkeys(faltantes)))
        return items, cust

    def _forma_pago(self, concepto: int) -> dict:
        fp = fetch_one(self.cur, "SELECT FIRST 1 ACCT, DESCRIPCION, PORCENT, DIAS FROM FOR_PAGO WHERE CONCEPTO = ? ORDER BY NUM_CUOTA",
                       (concepto,))
        if fp is None:
            raise PermanentError(f"La forma de pago {concepto} no existe en FOR_PAGO")
        return {"acct": _f(fp[0]), "descripcion": fp[1] or "", "porc": _f(fp[2]), "dias": int(fp[3] or 0)}

    def _cuotas_credito(self, concepto: int, saldo: float, fecha: datetime, inv: dict) -> list[dict]:
        """El saldo a crédito en las cuotas de FOR_PAGO (p.ej. CREDITO DOS CUOTAS: 8 y 30 días;
        30% / 70%). Si los porcentajes no suman 100 se reparte en partes iguales."""
        self.cur.execute("SELECT NUM_CUOTA, ACCT, DESCRIPCION, PORCENT, DIAS FROM FOR_PAGO WHERE CONCEPTO = ? ORDER BY NUM_CUOTA",
                         (concepto,))
        filas = self.cur.fetchall()
        if not filas:
            raise PermanentError(f"La forma de pago {concepto} no existe en FOR_PAGO")
        porcentajes = [_f(r[3]) for r in filas]
        if abs(sum(porcentajes) - 100) > 0.01:
            porcentajes = [100 / len(filas)] * len(filas)
        cuotas, asignado = [], 0.0
        for i, (_, acct, desc, porc, dias) in enumerate(filas):
            valor = round(saldo - asignado, 2) if i == len(filas) - 1 else round(saldo * porcentajes[i] / 100, 2)
            asignado += valor
            fp = {"acct": _f(acct), "descripcion": (desc or "").strip(), "porc": porcentajes[i], "dias": int(dias or 0)}
            # Una sola cuota respeta el vencimiento elegido en la web; con varias, cada una con sus días
            if len(filas) == 1 and inv.get("due_date"):
                vence = to_datetime(inv["due_date"])
            else:
                vence = fecha + timedelta(days=fp["dias"])
            cuotas.append({"concepto": concepto, "valor": valor, "fecha": vence, "fp": fp, "referencia": ""})
        return cuotas

    def resolve_payments(self, inv: dict, fecha: datetime) -> list[dict]:
        """Cuotas de PAGOS: los pagos de la web (contado) + las formas de pago a crédito con su valor
        (facturas anteriores: el saldo con la forma de pago a crédito)."""
        cuotas = []
        for p in inv["payments"]:
            try:
                concepto = int(str(p["method_code"]).strip())
            except ValueError:
                raise PermanentError(f"El método de pago '{p['method_code']}' no es un CONCEPTO de FOR_PAGO")
            fp = self._forma_pago(concepto)
            cuotas.append({"concepto": concepto, "valor": _f(p["amount"]), "fecha": to_datetime(p["payment_date"]), "fp": fp,
                           "referencia": p.get("reference") or ""})

        # Formas de pago a crédito elegidas en la web, cada una con su valor (y sus cuotas de FOR_PAGO)
        partes = inv.get("credit_parts") or []
        for parte in partes:
            try:
                concepto = int(str(parte["method_code"]).strip())
            except ValueError:
                raise PermanentError(f"La forma de pago '{parte['method_code']}' no es un CONCEPTO de FOR_PAGO")
            una = dict(inv, due_date=None) if len(partes) > 1 else inv
            cuotas.extend(self._cuotas_credito(concepto, round(_f(parte["amount"]), 2), fecha, una))

        saldo = round(_f(inv["total"]) - sum(c["valor"] for c in cuotas), 2)
        if saldo > 0.005:
            concepto = inv.get("credit_method_code")
            if not concepto:
                raise PermanentError("La factura tiene saldo y no tiene forma de pago del saldo (crédito)")
            try:
                concepto = int(str(concepto).strip())
            except ValueError:
                raise PermanentError(f"La forma de pago del saldo '{concepto}' no es un CONCEPTO de FOR_PAGO")
            cuotas.extend(self._cuotas_credito(concepto, saldo, fecha, inv))
        elif saldo < -0.005:
            raise PermanentError(f"Los pagos superan el total de la factura en {-saldo:,.2f}")
        return cuotas

    def centro_costo(self, ccost) -> str:
        if ccost not in self._cc_cache:
            row = fetch_one(self.cur, "SELECT FIRST 1 DESCRIPCION FROM LISTA WHERE TIPO = 'CC' AND CODIGO = ?", (ccost,)) if ccost else None
            self._cc_cache[ccost] = row[0] if row and row[0] else ""
        return self._cc_cache[ccost]

    def valid_cc_acct(self, acct):
        if not acct:
            return None
        row = fetch_one(self.cur, "SELECT FIRST 1 ACCT FROM ACCT WHERE ACCT = ? AND TPOAPLCCION = 'CC'", (acct,))
        return row[0] if row else None

    # ── factura completa ──────────────────────────────────────────────────────
    def write(self, inv: dict) -> tuple[str, int, bool]:
        """Graba la factura en la transacción actual (sin commit). Retorna (tipo, número, creada)."""
        # Tipo y bodega elegidos en la web; si no, los configurados aquí / los del tipo (FATIPDOC)
        doc = self.resolve_doc(inv.get("doc_type"), inv.get("sai_user"))
        if (inv.get("warehouse") or "").strip():
            doc["bodega"] = inv["warehouse"].strip()
        ref = f"WEB{inv['id']}"
        # Solo la marca con la empresa: PONUMBER = WEB<id> se repite entre empresas (y con otros sistemas)
        existing = fetch_one(self.cur, "SELECT FIRST 1 NUMBER FROM OE WHERE TIPO = ? AND COMMENTS CONTAINING ?",
                             (doc["tipo"], marca(inv["number"], self.empresa)))
        if existing:
            return doc["tipo"], existing[0], False

        fecha = to_datetime(inv["issue_date"]).replace(hour=0, minute=0, second=0, microsecond=0)
        items, cust = self.check_masters(inv)
        self.check_existencias(inv, items, doc["bodega"])
        pedido = inv.get("order")
        lineas_pedido = self.check_order(inv) if pedido else {}
        cuotas = self.resolve_payments(inv, fecha)

        tipo, suc, uid = doc["tipo"], doc["sucursal"], doc["usuario"]
        number = self.next_number(doc)
        nit = inv["third_party"]["identification"].strip()
        subtotal_bruto, descuento = _f(inv["subtotal"]), _f(inv["discount_total"])
        subtotal = round(subtotal_bruto - descuento, 2)   # SAI guarda el subtotal neto de descuento
        iva, total = _f(inv["tax_total"]), _f(inv["total"])
        letras = numero_a_letras(total)
        lineas_iva = [items[d["item_code"].strip()] for d in inv["details"]]
        duedate = to_datetime(inv["due_date"]) if inv.get("due_date") else max(c["fecha"] for c in cuotas) if cuotas else fecha
        comentario = " | ".join(p for p in ((inv.get("notes") or "").strip(), f"Factura web {inv['number']}",
                                            marca(inv["number"], self.empresa)) if p)
        bono_total = round(sum(_f(d.get("bonus_value")) for d in inv["details"] if d.get("is_bonus")), 2)
        # Datos del pedido que se factura (en SAI el encabezado de la factura lleva el pedido)
        if pedido:
            shipto = int(pedido.get("branch_code") or 0)
            vendedor = pedido["salesman_code"] if pedido.get("salesman_code") is not None else cust["vendedor"]
            enc_pedido = {"TIPO_PEDIDO": pedido["sai_type"], "PONUMBER": str(pedido["sai_number"]),
                          "OCNUMERO": (pedido.get("customer_po") or "").strip()}
        else:
            shipto, vendedor, enc_pedido = 0, cust["vendedor"], {"PONUMBER": ref}

        # 1. Encabezado
        insert(self.cur, self.schema, "OE", {
            "ID_EMPRESA": 1, "ID_SUCURSAL": suc, "NUMBER": number, "TIPO": tipo,
            "ID_USUARIO": uid, "ID_N": nit, "FECHA": fecha, "DUEDATE": duedate,
            "SUBTOTAL": subtotal, "SALESTAX": iva, "DESTOTAL": descuento, "TOTAL": total, "COST": 0,
            "LETRAS": letras, "LETRASSALDO": letras, "D": suc,
            "FORMAS_PAGO": "\r".join(dict.fromkeys(f"{c['concepto']} {c['fp']['descripcion']}" for c in cuotas)),
            "PAGOS": "\r".join(f"{c['concepto']}  {c['fecha']:%d/%m/%Y}  {c['valor']:,.2f}" for c in cuotas),
            "FORPAGVAL": "\r ".join(f"{c['valor']:.0f}" if float(c["valor"]).is_integer() else f"{c['valor']:.2f}" for c in cuotas),
            "IVA_FACTURA": f"{iva:,.2f}", "SUB_FACTURA": f"{subtotal:,.2f}",
            "TOT_FACTURA": f"{total:,.2f}", "DESC_FACTURA": f"{descuento:,.2f}",
            "CONCEPTOSIVA": ", ".join(dict.fromkeys(i["iva_nombre"] for i in lineas_iva if i["iva_nombre"])),
            "PORCENIVA": ", ".join(dict.fromkeys(f"{_f(d['tax_rate']):g}" for d in inv["details"])),
            "HORCRE": datetime.now().strftime("%H:%M:%S"),
            "COMMENTS": comentario, **enc_pedido,
            "SHIPTO": shipto, "SHIPTO2": str(shipto), "ENTITY": "1", "SALESMAN": vendedor, "TERMS": "1",
            "FECHA_ENTREGA": fecha, "FECHA_DESPACHO": fecha, "FECHA_CONSULTA": datetime.now(),
            "COD_MONEDA": "COP", "PREFIJO_POS": tipo,
            "PRINTED": "False", "POSTED": "False", "ONACCOUNT": "False", "CLOSED": "False",
            "EXPORTADA": "N", "ID_TIPOCARTERA": cust["tipo_cartera"], "CONNIIF": "S", "AUTOCREE": "RC", "SERIALES": "0",
            "DEV_FACTURA": number, "DEV_TIPOFAC": tipo, "NROAUTORIZAPAC": "0",
            "BONOTOTAL": bono_total,
            **dict.fromkeys(("PESO", "BULTOS", "PESO_N", "VALDEV", "TOTALCRUCEANTICIPO",
                             "SALDOANTICIPOS", "TIPOSERVICIOTRANS", "ID_EMPRESATALLER", "ID_SUCURSALTALLER",
                             "NUMEROTALLER"), 0),
            **dict.fromkeys(("FECHA_EGRESO", "HORA_INGRESO", "HORA_EGRESO"), FECHA_VACIA),
            **dict.fromkeys(("FECINIPER", "FECFINPER"), FECHA_VACIA_PERIODO),
        })

        # 2. Detalle (+ kardex)
        total_cost = 0.0
        mover = bool(self.m.get("mover_inventario", True))
        usados = set()
        for conteo, det in enumerate(inv["details"], start=1):
            code = det["item_code"].strip()
            # Línea de pedido: NUMITEM = PEDIDOD.CONTEO (así la relaciona SAI con el pedido)
            linea_ped = det.get("order_line") if pedido else None
            numitem = linea_ped if linea_ped and linea_ped not in usados else conteo
            usados.add(numitem)
            it = items[code]
            qty, price = _f(det["quantity"]), _f(det["unit_price"])
            bruto, dct = _f(det["subtotal"]), _f(det["discount_amount"])
            neto, vlr_iva, tasa = bruto - dct, _f(det["tax_amount"]), _f(det["tax_rate"])
            cost = it["costp"]
            if it["kitlevel"] > 0:
                row = fetch_one(self.cur, "SELECT SUM(IC.COSTP * K.QTY) FROM KITS K JOIN ITEM IC ON IC.ITEM = K.ITEM WHERE K.KITNO = ?", (code,))
                if row and row[0] is not None:
                    cost = float(row[0])
            total_cost += cost * qty
            dpto, ccost = doc["dpto"] or it["dpto"], doc["ccost"] or it["ccost"]

            es_bono = bool(det.get("is_bonus"))
            campos_pedido = {"TIPO_PEDIDO": pedido["sai_type"], "NUMERO_PEDIDO": pedido["sai_number"],
                             "DOC_RESPALDO": pedido["sai_type"], "NUMERO_RESPALDO": pedido["sai_number"]} \
                if linea_ped else {"NUMERO_PEDIDO": 0}
            insert(self.cur, self.schema, "OEDET", {
                "CONTEO": conteo, "NUMITEM": numitem, **campos_pedido,
                "BONO": "S" if es_bono else "N", "TOTALBONO": round(_f(det.get("bonus_value")), 2) if es_bono else 0,
                "ID_EMPRESA": 1, "ID_SUCURSAL": suc, "NUMBER": number, "TIPO": tipo, "ID_USUARIO": uid,
                "ITEM": code, "LOCATION": (det.get("warehouse") or "").strip() or doc["bodega"], "DESCRIP_ITEM": det["description"] or it["descripcion"],
                "QTYSHIP": qty, "PRICE": price, "EXTEND": bruto,
                "DCT": _f(det["discount_rate"]), "VLR_DCT": dct, "TOTALDCT": dct,
                "IVA": clamp_smallint(it["iva"]), "PORC_IVA": tasa, "VLR_IVA": vlr_iva,
                "PRECIOIVA": round(price * (1 + tasa / 100), 2),
                "COST": cost, "MARVAL": neto - cost * qty,
                "TIPO_FACTOR": "Unidad", "COD_UNIDAD_VENTA": "Und", "FACTOR": 1,
                "DOBLE_UNIDAD": "False", "FALLO": "False", "MANDANTE": "0",
                "COD_TALLA": "N/A", "COD_COLOR": "N/A", "PROYECTO": "", "ACTIVIDAD": "",
                "DPTO": dpto, "CCOST": ccost, "COD_CENTRO": ccost, "DESCRIP_CENTRO": self.centro_costo(ccost),
                "RTFTIP": it["rtftip"], "RTFITEM": it["rtfitem"], "RTFBASEMIN": it["rtfbasemin"],
                **dict.fromkeys(("COSTO_AJUSTE", "POSICION", "ID_EMPRESATALLER", "ID_SUCURSALTALLER", "NUMEROTALLER"), 0),
                **dict.fromkeys(("FECHAINI", "FECHAFIN", "FEC_SUMINISTRO", "HORA_SUMINISTRO"), FECHA_VACIA),
            })

            if it["kitlevel"] > 0:
                self.cur.execute("SELECT IC.ITEM, K.QTY, IC.COSTP, IC.TIPO FROM KITS K JOIN ITEM IC ON IC.ITEM = K.ITEM WHERE K.KITNO = ?", (code,))
                for comp_item, comp_qty, comp_cost, comp_tipo in self.cur.fetchall():
                    comp_item, comp_qty, comp_cost = comp_item.strip(), _f(comp_qty), _f(comp_cost)
                    insert(self.cur, self.schema, "OEDET_KITS", {
                        "E": 1, "S": suc, "TIPO": tipo, "NUMBER": number, "NUMITEM": numitem,
                        "KIT": code, "ITEM": comp_item, "LOC": (det.get("warehouse") or "").strip() or doc["bodega"],
                        "QTYKIT": comp_qty, "QTYFAC": qty, "COSTP": comp_cost * comp_qty,
                    })
                    if mover and (comp_tipo or "").strip().upper() == "I":
                        self._itemact({**doc, "bodega": (det.get("warehouse") or "").strip() or doc["bodega"]}, number, fecha, nit, numitem, comp_item, -abs(qty * comp_qty), comp_cost)
            elif mover and it["tipo"] == "I":
                self._itemact({**doc, "bodega": (det.get("warehouse") or "").strip() or doc["bodega"]}, number, fecha, nit, numitem, code, -abs(qty), cost)

        self.cur.execute("UPDATE OE SET COST = ? WHERE ID_EMPRESA = 1 AND ID_SUCURSAL = ? AND TIPO = ? AND NUMBER = ?",
                         (total_cost, suc, tipo, number))

        # 3. Pagos (CONTA = 'False': la contabilización se hace desde SAI)
        genera_cartera = False
        for cuota, c in enumerate(cuotas, start=1):
            fp = c["fp"]
            insert(self.cur, self.schema, "PAGOS", {
                "EMPRESA": 1, "SUCURSAL": suc, "NUMERO": number, "TIPO": tipo, "NUM_CUOTA": cuota,
                "CONTEO": cuota, "USUARIO": uid, "ACCT": fp["acct"], "CONCEPTO": c["concepto"],
                "DESCRIPCION": fp["descripcion"], "PORC": fp["porc"], "DIAS": fp["dias"],
                "FECHA": c["fecha"], "COD_BANCO": 0, "PLAZA": "",
                "VLR_PAGO": c["valor"], "VALRECIB": c["valor"], "CONTA": "False", "TIPO_REF": "", "REFERENCIA": 0,
                "ID_N": nit, "NROCRUCE": 0, "TIPOCRUCE": "", "CUOTACRUCE": 0,
                "DPTO": doc["dpto"], "CC": doc["ccost"],
            })
            if self.valid_cc_acct(fp["acct"]) is not None:
                genera_cartera = True

        # Cartera: si alguna forma de pago tiene cuenta tipo CC (ACCT.TPOAPLCCION), la genera el
        # procedimiento de SAI, igual que al grabar la factura en SAI (borra y recrea CARPRO desde PAGOS)
        if genera_cartera:
            try:
                self.cur.execute("EXECUTE PROCEDURE OE_ACTUALIZAR_CARTERA ?, ?, ?, ?", (1, suc, tipo, number))
            except Exception as e:
                raise RuntimeError(f"OE_ACTUALIZAR_CARTERA: {e}") from e

        # 4. El pedido queda facturado (total o parcial) en SAI
        if pedido:
            self.mark_order_invoiced(doc, number, inv, lineas_pedido)

        # 5. Consecutivo
        self.cur.execute("UPDATE TIPDOC SET CONSECUTIVO = ? WHERE CLASE = ? AND (CONSECUTIVO IS NULL OR CONSECUTIVO <= ?)",
                         (number + 1, tipo, number))
        return tipo, number, True

    # ── pedido que se factura ─────────────────────────────────────────────────
    def check_order(self, inv: dict) -> dict:
        """El pedido debe estar en SAI y sus líneas tener pendiente suficiente
        (QTYORDER - QTY_REMISIONADA - QTYSHIP, como SAI al cargar el pedido en la factura)."""
        ped = inv["order"]
        tipo, numero = ped["sai_type"], int(ped["sai_number"])
        cab = fetch_one(self.cur, "SELECT FIRST 1 ID_N, ID_SUCURSAL FROM PEDIDOE WHERE TIPO = ? AND NUMBER = ?", (tipo, numero))
        if cab is None:
            raise PermanentError(f"El pedido {tipo}-{numero} ({ped['number']}) no existe en SAI (PEDIDOE)")
        nit = inv["third_party"]["identification"].strip()
        if (cab[0] or "").strip() != nit:
            raise PermanentError(f"El pedido {tipo}-{numero} es del tercero {(cab[0] or '').strip()}, no de {nit}")
        lineas, pedir = {}, {}
        for det in inv["details"]:
            if det.get("order_line"):
                pedir[det["order_line"]] = pedir.get(det["order_line"], 0.0) + _f(det["quantity"])
        for conteo, qty in pedir.items():
            row = fetch_one(self.cur, """
                SELECT FIRST 1 ITEM, QTYORDER, QTYSHIP, QTY_REMISIONADA, ESTADO FROM PEDIDOD
                WHERE TIPO = ? AND NUMBER = ? AND ID_SUCURSAL = ? AND CONTEO = ?""", (tipo, numero, cab[1], conteo))
            if row is None:
                raise PermanentError(f"La línea {conteo} del pedido {tipo}-{numero} no existe en SAI (PEDIDOD)")
            item, qorder, qship, qrem, estado = (row[0] or "").strip(), _f(row[1]), abs(_f(row[2])), _f(row[3]), (row[4] or "").strip().upper()
            pendiente = qorder - (qrem + qship)
            if estado not in ("PENDIENTE", "PARCIAL") or qty > pendiente + 0.0001:
                raise PermanentError(f"La línea {conteo} ({item}) del pedido {tipo}-{numero} tiene pendiente "
                                     f"{max(pendiente, 0):g} en SAI (estado {estado or '-'}) y se facturan {qty:g}")
            lineas[conteo] = {"qtyorder": qorder, "qtyship": qship, "qtyrem": qrem, "facturar": qty}
        return {"sucursal": cab[1], "lineas": lineas}

    def mark_order_invoiced(self, doc: dict, number: int, inv: dict, info: dict) -> None:
        ped = inv["order"]
        tipo_ped, num_ped, suc_ped = ped["sai_type"], int(ped["sai_number"]), info["sucursal"]
        for conteo, l in info["lineas"].items():
            nuevo = l["qtyship"] + l["facturar"]
            estado = "DESPACHADO" if nuevo + l["qtyrem"] >= l["qtyorder"] - 0.0001 else "PARCIAL"
            self.cur.execute("UPDATE PEDIDOD SET QTYSHIP = ?, ESTADO = ? WHERE TIPO = ? AND NUMBER = ? AND ID_SUCURSAL = ? AND CONTEO = ?",
                             (nuevo, estado, tipo_ped, num_ped, suc_ped, conteo))
        row = fetch_one(self.cur, """
            SELECT COUNT(*) FROM PEDIDOD WHERE TIPO = ? AND NUMBER = ? AND ID_SUCURSAL = ?
            AND COALESCE(QTYSHIP, 0) < QTYORDER AND ESTADO <> 'DESPACHADO'""", (tipo_ped, num_ped, suc_ped))
        estado_ped = "DESPACHADO" if row and row[0] == 0 else "PARCIAL"
        sets = ["PONUMBER = ?"] + (["ESTADO = ?"] if self.schema.has("PEDIDOE", "ESTADO") else [])
        params = [str(number)] + ([estado_ped] if len(sets) > 1 else [])
        self.cur.execute(f"UPDATE PEDIDOE SET {', '.join(sets)} WHERE TIPO = ? AND NUMBER = ? AND ID_SUCURSAL = ?",
                         (*params, tipo_ped, num_ped, suc_ped))
        if self.schema.has_table("PEDFACT"):
            insert(self.cur, self.schema, "PEDFACT", {
                "EMPRESA": 1, "SUCURSAL": doc["sucursal"], "USUARIO": doc["usuario"], "NUMERO_FACTURA": number,
                "NUMERO_PEDIDO": num_ped, "TIPO": doc["tipo"], "TIPO_PEDIDO": tipo_ped,
            })

    def check_existencias(self, inv: dict, items: dict, bodega: str = "") -> None:
        """Solo la factura mueve inventario: no se graba si SAI no tiene existencias en la bodega de la
        línea (SUM(ITEMACT.QTY) por LOCATION) para los ítems de inventario (TIPO 'I'). Queda con error
        y se reintenta en el siguiente ciclo."""
        if not (self.m.get("mover_inventario", True) and self.m.get("validar_existencias", True)):
            return
        pedir: dict[tuple[str, str], float] = {}
        for d in inv["details"]:
            code = d["item_code"].strip()
            it = items[code]
            if it["tipo"] == "I" and not it["kitlevel"]:
                loc = (d.get("warehouse") or "").strip() or bodega
                pedir[(code, loc)] = pedir.get((code, loc), 0.0) + abs(_f(d["quantity"]))
        faltan = []
        for (code, loc), qty in pedir.items():
            row = fetch_one(self.cur, "SELECT COALESCE(SUM(QTY), 0) FROM ITEMACT WHERE ITEM = ? AND LOCATION = ?",
                            (code, loc))
            disponible = _f(row[0]) if row else 0.0
            if qty > disponible + 0.0001:
                faltan.append(f"{code} en la bodega {loc} (disponible {max(disponible, 0):g}, a facturar {qty:g})")
        if faltan:
            raise PermanentError("No es posible facturar por existencias del producto " + "; ".join(faltan))

    def _itemact(self, doc, number, fecha, nit, numitem, item, qty, costp):
        insert(self.cur, self.schema, "ITEMACT", {
            "LOCATION": doc["bodega"], "ITEM": item, "ID_N": nit, "TIPO": doc["tipo"], "BATCH": number,
            "FECHA": fecha, "QTY": qty, "VALUNIT": costp, "TOTPARCIAL": costp * qty, "COSTOP": costp,
            "E": 1, "S": doc["sucursal"], "PRIORIDAD": 2, "NUMITEM": numitem, "QTYB": qty,
            "VALCDCT": 0, "VALCFLE": 0, "AJUSTE": 0, "COSTPAJUSTADO": 0, "TOTALAJUSTADO": 0,
            "SALDOU": 0, "SALDOPESOS": 0, "QTYREM": 0, "QTYPED": 0, "BO": 0, "RESERVA": 0,
            "COD_TALLA": "N/A", "COD_COLOR": "N/A", "CRUNUM": 0, "CRUTIP": "", "CRUREM": 0, "REMTIP": "",
        })


def _fallo(nube: NubeClient, inv: dict, mensaje: str, ciclo_id: int, destino: str = "") -> None:
    """Informa el error a la nube y lo registra en auditoría solo si cambió (evita repetirlo cada ciclo)."""
    try:
        nube.report(inv["id"], False, message=mensaje)
    except NubeError as e:
        mensaje += f" (además no se pudo informar a la nube: {e})"
    clave = f"error_factura:{destino}:{inv['id']}"
    if auditoria.get_estado(clave) != mensaje:
        auditoria.set_estado(clave, mensaje)
        auditoria.evento("facturas", "error", mensaje, ciclo_id=ciclo_id, direccion=DIR, referencia=inv["number"])


def migrar(fb_conn, nube: NubeClient, m: dict, ciclo_id: int, dry_run: bool = False, destino: str = "") -> dict:
    stats = {"pendientes": 0, "migradas": 0, "errores": 0}
    cur = fb_conn.cursor()
    writer = InvoiceWriter(cur, m, empresa=destino.rsplit("|", 1)[-1] if destino else "")
    after_id = 0
    for _ in range(MAX_LOTES):
        lote = nube.pending_invoices(LOTE, after_id)
        if not lote:
            break
        stats["pendientes"] += len(lote)
        for inv in lote:
            after_id = max(after_id, inv["id"])
            try:
                tipo, numero, creada = writer.write(inv)
                if dry_run:
                    fb_conn.rollback()
                    auditoria.evento("facturas", "info", f"Simulación: se crearía {tipo}-{numero}", ciclo_id=ciclo_id,
                                     direccion=DIR, referencia=inv["number"])
                    continue
                fb_conn.commit()
            except PermanentError as e:
                fb_conn.rollback()
                stats["errores"] += 1
                _fallo(nube, inv, f"No se pasó: {e}", ciclo_id, destino)
                continue
            except Exception as e:
                fb_conn.rollback()
                stats["errores"] += 1
                _fallo(nube, inv, f"Error grabando en Firebird: {e}", ciclo_id, destino)
                continue

            ref = f"{tipo}-{numero}"
            try:
                nube.report(inv["id"], True, document_ref=ref)
            except NubeError as e:
                auditoria.evento("facturas", "error",
                                 f"Creada en SAI como {ref}, pero no se pudo confirmar en la nube: {e}. "
                                 "Se confirmará en el siguiente ciclo (no se duplica).",
                                 ciclo_id=ciclo_id, direccion=DIR, referencia=inv["number"])
                continue
            auditoria.set_estado(f"error_factura:{destino}:{inv['id']}", None)
            stats["migradas"] += 1
            detalle = "creada" if creada else "ya existía en SAI (se confirmó en la nube)"
            auditoria.evento("facturas", "ok",
                             f"{inv['number']} → {ref} {detalle}: {inv['third_party']['name']}, total {_f(inv['total']):,.2f}",
                             ciclo_id=ciclo_id, direccion=DIR, referencia=inv["number"])
        if len(lote) < LOTE:
            break
    return stats
