"""Firebird -> nube: existencias de los ítems (SUM(ITEMACT.QTY) por ítem y por bodega).

Se ejecuta con su propio intervalo corto (migracion.intervalo_existencias_segundos) para
que la web vea las existencias casi en tiempo real. Solo se envían los ítems cuyo saldo
cambió desde el último envío exitoso (el mapa enviado se guarda en migrador.db).
"""
import json

import auditoria
from api_nube import NubeClient
from firebird import text

DIR = "firebird->nube"
ESTADO = "existencias_enviadas"


def leer_existencias(cur, m: dict) -> dict[str, dict]:
    """{código de ítem: {"stock": total, "warehouses": {bodega: SUM(QTY)}}} para todos los ítems de ITEM.

    El total y las bodegas se limitan a bodegas_existencias si está configurado. Las bodegas con
    saldo 0 no se envían (un ítem sin movimientos queda con stock 0 y sin bodegas)."""
    bodegas = [str(b).strip() for b in m.get("bodegas_existencias", []) if str(b).strip()]
    filtro, params = "", []
    if bodegas:
        filtro = f" AND A.LOCATION IN ({', '.join('?' * len(bodegas))})"
        params = bodegas
    cur.execute(f"""
        SELECT I.ITEM, A.LOCATION, COALESCE(SUM(A.QTY), 0)
        FROM ITEM I LEFT JOIN ITEMACT A ON A.ITEM = I.ITEM{filtro}
        GROUP BY I.ITEM, A.LOCATION
    """, params)
    out: dict[str, dict] = {}
    for code, loc, qty in cur.fetchall():
        code = text(code)
        if not code:
            continue
        e = out.setdefault(code, {"stock": 0.0, "warehouses": {}})
        qty = round(float(qty or 0), 4)
        e["stock"] = round(e["stock"] + qty, 4)
        loc = text(loc)
        if loc and qty:
            e["warehouses"][loc] = round(e["warehouses"].get(loc, 0) + qty, 4)
    return out


def sincronizar(fb_conn, nube: NubeClient, m: dict, ciclo_id=None, forzar: bool = False, destino: str = "") -> dict:
    """Envía los cambios de existencias. Retorna {"leidos", "enviados", "no_encontrados"}."""
    cur = fb_conn.cursor()
    actual = leer_existencias(cur, m)
    fb_conn.commit()  # cierra la transacción de lectura: el siguiente ciclo ve los movimientos nuevos

    try:
        anterior = {} if forzar else json.loads(auditoria.get_estado(f"{ESTADO}:{destino}") or "{}")
    except ValueError:
        anterior = {}
    cambios = [{"code": code, **e} for code, e in actual.items() if anterior.get(code) != e]
    if not cambios:
        return {"leidos": len(actual), "enviados": 0, "no_encontrados": 0}

    res = nube.stock(cambios)
    auditoria.set_estado(f"{ESTADO}:{destino}", json.dumps(actual))
    if anterior:  # el primer envío completo no se detalla
        muestra = ", ".join(f"{c['code']}={c['stock']:g}" for c in cambios[:8])  # total de todas las bodegas
        mas = f" y {len(cambios) - 8} más" if len(cambios) > 8 else ""
        auditoria.evento("existencias", "ok", f"Existencias actualizadas ({len(cambios)}): {muestra}{mas}",
                         ciclo_id=ciclo_id, direccion=DIR)
    else:
        auditoria.evento("existencias", "ok", f"Existencias iniciales enviadas: {len(cambios)} ítems",
                         ciclo_id=ciclo_id, direccion=DIR)
    return {"leidos": len(actual), "enviados": len(cambios), "no_encontrados": res.get("not_found", 0)}
