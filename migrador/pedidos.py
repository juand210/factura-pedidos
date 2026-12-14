"""Nube -> Firebird: pedidos de la web como pedidos de SAI (PEDIDOE / PEDIDOD).

Graba igual que el sincronizador de la app de pedidos PHP (Pedidos-Web/Sincronizador):
  - PEDIDOE con ESTADO = 'PENDIENTE', SUCCLIENTE = sucursal (dirección de envío) del cliente,
    SALESMAN = vendedor, CONCEPTO = forma de pago, OCNUMERO = orden de compra del cliente,
    COMMENTS = nota general, BONOTOTAL = valor de las líneas "para cambio".
  - PEDIDOD por línea con QTYORDER = cantidad pedida, QTYSHIP = 0 (lo facturado),
    QTY_REMISIONADA = 0, ESTADO = 'PENDIENTE', CONTEO = línea, BONO = 'S'/'N', TOTALBONO.
  - TIPDOC.CONSECUTIVO + 1 (el número del pedido en SAI).

SAI carga el pedido en la factura leyendo PEDIDOD con ESTADO PENDIENTE/PARCIAL y QTYSHIP < QTYORDER
(memoryfactura.pas). Hasta que el pedido no esté aquí, la web no deja cargarlo en una factura.

Idempotencia: COMMENTS lleva la marca "[WEB <empresa> PW-000123]". Si ya existe un PEDIDOE con esa marca no
se vuelve a crear (sirve si se grabó en Firebird pero no se alcanzó a confirmar en la nube).
"""
from datetime import datetime

import auditoria
from api_nube import NubeClient, NubeError
from facturas import InvoiceWriter, _f, marca
from firebird import FECHA_VACIA, PermanentError, fetch_one, insert, to_datetime

DIR = "nube->firebird"
LOTE = 20
MAX_LOTES = 10


class OrderWriter(InvoiceWriter):
    def tipo_pedido(self, order: dict | None = None) -> str:
        """El tipo elegido en la web (TIPDOC con TIPO = 'PE'); si no, el configurado aquí."""
        tipo = str((order or {}).get("doc_type") or self.m.get("tipo_pedido") or "").strip()[:5]
        if not tipo:
            raise PermanentError("No está configurado el tipo de pedido (TIPDOC) en el migrador")
        return tipo

    def existente(self, tipo: str, numero_web: str):
        return fetch_one(self.cur, "SELECT FIRST 1 NUMBER FROM PEDIDOE WHERE TIPO = ? AND COMMENTS CONTAINING ?",
                         (tipo, marca(numero_web, self.empresa)))

    def write(self, order: dict) -> tuple[str, int, bool]:
        """Graba el pedido en la transacción actual (sin commit). Retorna (tipo, número, creado)."""
        doc = self.resolve_doc(self.tipo_pedido(order), order.get("sai_user"))
        tipo, suc, uid = doc["tipo"], doc["sucursal"], doc["usuario"]
        row = self.existente(tipo, order["number"])
        if row:
            return tipo, row[0], False

        items, cust = self.check_masters(order)
        nit = order["third_party"]["identification"].strip()
        sucursal_cliente = int(order.get("branch_code") or 0)
        if sucursal_cliente and self.schema.has_table("SHIPTO") and fetch_one(
                self.cur, "SELECT FIRST 1 1 FROM SHIPTO WHERE ID_N = ? AND SUCCLIENTE = ?", (nit, sucursal_cliente)) is None:
            raise PermanentError(f"La sucursal {sucursal_cliente} del cliente {nit} no existe en SHIPTO")

        concepto = None
        if order.get("payment_method_code"):
            try:
                concepto = int(str(order["payment_method_code"]).strip())
            except ValueError:
                raise PermanentError(f"La forma de pago '{order['payment_method_code']}' no es un CONCEPTO de FOR_PAGO")
            self._forma_pago(concepto)  # valida que exista

        bodega = (order.get("warehouse") or "").strip() or doc["bodega"]
        vendedor = order.get("salesman_code")
        if vendedor is None:
            vendedor = cust["vendedor"]
        fecha = to_datetime(order["order_date"]).replace(hour=0, minute=0, second=0, microsecond=0)
        entrega = to_datetime(order["delivery_date"]) if order.get("delivery_date") else fecha
        number = self.next_number(doc, "PEDIDOE")

        subtotal_bruto, descuento = _f(order["subtotal"]), _f(order["discount_total"])
        subtotal = round(subtotal_bruto - descuento, 2)
        iva, total, bono = _f(order["tax_total"]), _f(order["total"]), _f(order["bonus_total"])
        comentario = " | ".join(p for p in (
            (order.get("notes") or "").strip(),
            f"Pedido web {order['number']} ({order.get('created_by') or ''})",
            marca(order["number"], self.empresa),
        ) if p)
        ahora = datetime.now()

        # 1. Encabezado
        insert(self.cur, self.schema, "PEDIDOE", {
            "ID_EMPRESA": 1, "ID_SUCURSAL": suc, "TIPO": tipo, "NUMBER": number,
            # Como un pedido hecho en SAI: ID_USUARIO = usuario de ingreso, ID_USUARIO_FACTURACION = FATIPDOC;
            # TIPO_PEDIDO = la clase de la pantalla de pedidos (NEGOCIO); sin ella SAI no lo lista
            "ID_USUARIO": (self.m.get("usuario_ingreso") or "SAI").strip(), "ID_USUARIO_FACTURACION": uid,
            "TIPO_PEDIDO": (self.m.get("clase_pedido") or "NEGOCIO").strip(),
            "ID_N": nit, "SUCCLIENTE": sucursal_cliente,
            "ENTITY": "1", "SALESMAN": vendedor, "NUMBERFROM": 0, "NUMBERTO": 0,
            "FECHA": fecha, "DUEDATE": entrega, "FECHA_ENTREGA": entrega,
            "SUBTOTAL": subtotal, "COST": 0, "SALESTAX": iva, "FEDTAX": 0, "DISC1": 0, "DISC2": 0, "DISC3": 0,
            "DESTOTAL": descuento, "TOTAL": total, "TOTALPEDIDO": total, "BONOTOTAL": bono,
            "ONACCOUNT": "False", "PRINTED": "False", "POSTED": "False", "CLOSED": "False",
            "PONUMBER": "", "TERMS": "1", "ESTADO": "PENDIENTE", "AUTORIZADO": "True", "APROB_BANCO": "True",
            "CONCEPTO": concepto, "OCNUMERO": (order.get("customer_po") or "").strip(),
            "COMMENTS": comentario, "HORA": ahora.strftime("%I:%M:%S %p"), "FECHA_SISTEMA": ahora,
            "REMISIONADO": "N", "SINC": "S", "VALOR_ABONO": 0,
        })

        # 2. Detalle
        total_cost = 0.0
        for det in order["details"]:
            code = det["item_code"].strip()
            it = items[code]
            qty, price = _f(det["quantity"]), _f(det["unit_price"])
            bruto, dct = _f(det["subtotal"]), _f(det["discount_amount"])
            tasa = _f(det["tax_rate"])
            es_bono = bool(det.get("is_bonus"))
            valor_bono = round(bruto - dct, 2) if es_bono else 0
            iva_linea = 0 if es_bono else round(_f(det["tax_amount"]), 2)
            if es_bono:  # "para cambio": no suma al pedido; su valor va en TOTALBONO (como en la factura)
                bruto = dct = 0.0
            total_cost += it["costp"] * qty
            dpto, ccost = doc["dpto"] or it["dpto"], doc["ccost"] or it["ccost"]
            insert(self.cur, self.schema, "PEDIDOD", {
                "ID_EMPRESA": 1, "ID_SUCURSAL": suc, "TIPO": tipo, "NUMBER": number, "CONTEO": det["line"],
                "ITEM": code, "IMPOVENTA": 0, "LOCATION": (det.get("warehouse") or "").strip() or bodega,
                "QTYSHIP": 0, "QTYORDER": qty, "QTY_REMISIONADA": 0,
                "PRICE": price, "PRECIO_VENDEDOR": price, "EXTEND": round(bruto, 2), "TAXES": 0, "COST": it["costp"],
                "NOTES": (det.get("notes") or "").strip(), "DIAS_GARANTIA": 0,
                "DCT": _f(det["discount_rate"]), "TOTALDCT": dct, "VLR_DCT": dct,
                "VLR_IVA": iva_linea, "PORC_IVA": tasa,
                "PRECIOIVA": round(price * (1 + tasa / 100), 2),
                "CAJAS": 0, "PESO_BRUTO": 0, "TIPO_FACTOR": "Unidad", "DOBLE_UNIDAD": "False", "USAR_DESVIACION": "False",
                "DESVIACIONP": 0, "PESO_PROMEDIOI": 0, "FALLO": "False", "PESO_NETOI": 0,
                "AUTORIZADO": "False", "ORIGEN": "", "NUM_SERIAL": "", "BO": 0, "RESERVA": 0,
                "DCTADICIONAL": 0, "DCTFIJO": 0, "DCTO_AD1": 0, "DCTO_AD2": 0, "VLR_DCTFIJO": 0,
                "VLR_DCTOAD1": 0, "VLR_DCTOAD2": 0, "VLR_DCTOADICIONAL": 0,
                "ESTADO": "PENDIENTE", "TIPO_COTIZA": "", "NUMERO_COTIZA": 0, "KITNO": "", "KIT_DESCRIPCION": "",
                "OCNUMERO": (order.get("customer_po") or "").strip(), "MANDANTE": "0",
                "COD_CENTRO": ccost, "DESCRIP_CENTRO": self.centro_costo(ccost), "DIAS_ITEM": 0, "KILOMETRAJES": 0,
                "PORC_COMI": 0, "PROYECTO": "", "ACTIVIDAD": "", "DPTO": dpto, "CCOST": ccost,
                "COD_TALLA": "N/A", "COD_COLOR": "N/A",
                "BONO": "S" if es_bono else "N", "TOTALBONO": valor_bono,
                "FECHAAPRODUCIR": FECHA_VACIA,
            })

        self.cur.execute("UPDATE PEDIDOE SET COST = ? WHERE ID_EMPRESA = 1 AND ID_SUCURSAL = ? AND TIPO = ? AND NUMBER = ?",
                         (total_cost, suc, tipo, number))

        # 3. Consecutivo
        self.cur.execute("UPDATE TIPDOC SET CONSECUTIVO = ? WHERE CLASE = ? AND (CONSECUTIVO IS NULL OR CONSECUTIVO <= ?)",
                         (number + 1, tipo, number))
        return tipo, number, True


def _fallo(nube: NubeClient, order: dict, mensaje: str, ciclo_id: int, destino: str = "") -> None:
    try:
        nube.report_order(order["id"], False, message=mensaje)
    except NubeError as e:
        mensaje += f" (además no se pudo informar a la nube: {e})"
    clave = f"error_pedido:{destino}:{order['id']}"
    if auditoria.get_estado(clave) != mensaje:
        auditoria.set_estado(clave, mensaje)
        auditoria.evento("pedidos", "error", mensaje, ciclo_id=ciclo_id, direccion=DIR, referencia=order["number"])


def migrar(fb_conn, nube: NubeClient, m: dict, ciclo_id: int, dry_run: bool = False, destino: str = "") -> dict:
    stats = {"pendientes": 0, "migrados": 0, "errores": 0}
    cur = fb_conn.cursor()
    writer = OrderWriter(cur, m, empresa=destino.rsplit("|", 1)[-1] if destino else "")
    after_id = 0
    for _ in range(MAX_LOTES):
        lote = nube.pending_orders(LOTE, after_id)
        if not lote:
            break
        stats["pendientes"] += len(lote)
        for order in lote:
            after_id = max(after_id, order["id"])
            try:
                tipo, numero, creado = writer.write(order)
                if dry_run:
                    fb_conn.rollback()
                    auditoria.evento("pedidos", "info", f"Simulación: se crearía el pedido {tipo}-{numero}",
                                     ciclo_id=ciclo_id, direccion=DIR, referencia=order["number"])
                    continue
                fb_conn.commit()
            except PermanentError as e:
                fb_conn.rollback()
                stats["errores"] += 1
                _fallo(nube, order, f"No se pasó: {e}", ciclo_id, destino)
                continue
            except Exception as e:
                fb_conn.rollback()
                stats["errores"] += 1
                _fallo(nube, order, f"Error grabando en Firebird: {e}", ciclo_id, destino)
                continue

            ref = f"{tipo}-{numero}"
            try:
                nube.report_order(order["id"], True, sai_type=tipo, sai_number=numero)
            except NubeError as e:
                auditoria.evento("pedidos", "error",
                                 f"Creado en SAI como {ref}, pero no se pudo confirmar en la nube: {e}. "
                                 "Se confirmará en el siguiente ciclo (no se duplica).",
                                 ciclo_id=ciclo_id, direccion=DIR, referencia=order["number"])
                continue
            auditoria.set_estado(f"error_pedido:{destino}:{order['id']}", None)
            stats["migrados"] += 1
            detalle = "creado" if creado else "ya existía en SAI (se confirmó en la nube)"
            auditoria.evento("pedidos", "ok",
                             f"{order['number']} → {ref} {detalle}: {order['third_party']['name']}, total {_f(order['total']):,.2f}",
                             ciclo_id=ciclo_id, direccion=DIR, referencia=order["number"])
        if len(lote) < LOTE:
            break
    return stats
