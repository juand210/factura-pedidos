"""Nube -> Firebird: vendedores creados o modificados en la web (VENDEDOR).

Se ejecuta en cada ciclo antes de leer los catálogos (si la sincronización de vendedores está
activa). Si el IDVEND ya existe en SAI se actualizan nombre, teléfono, identificación y estado;
si no, se crea con los datos estándar de SAI (empresa 1, sucursal 1, comisiones y zona en 0).
"""
import auditoria
from api_nube import NubeClient, NubeError
from firebird import Schema, fetch_one, insert

DIR = "nube->firebird"


def _activo(is_active: bool) -> str:
    return "True" if is_active else "False"


def grabar(cur, v: dict) -> bool:
    """Graba el vendedor en la transacción actual (sin commit). Retorna True si lo creó."""
    schema = Schema(cur)
    code = int(v["code"])
    nombre = (v.get("name") or "").strip()[:30] or f"VENDEDOR {code}"
    datos = {"NOMBRE": nombre, "TELEFONO": (v.get("phone") or "").strip()[:16] or None,
             "ID_N": (v.get("identification") or "").strip()[:30] or None,
             "ACTIVO": _activo(v.get("is_active", True))}
    datos = {k: val for k, val in datos.items() if schema.has("VENDEDOR", k)}
    if fetch_one(cur, "SELECT FIRST 1 IDVEND FROM VENDEDOR WHERE IDVEND = ?", (code,)):
        sets = ", ".join(f"{k} = ?" for k in datos)
        cur.execute(f"UPDATE VENDEDOR SET {sets} WHERE IDVEND = ?", (*datos.values(), code))
        return False
    # insert() ignora columnas que no existan y completa las obligatorias sin valor por defecto
    insert(cur, schema, "VENDEDOR", {"IDVEND": code, **datos, "E": 1, "S": 1, "CUSTPP_DEFAULT": "N"})
    return True


def migrar(fb_conn, nube: NubeClient, ciclo_id: int, dry_run: bool = False) -> dict:
    stats = {"pendientes": 0, "migrados": 0, "errores": 0}
    try:
        pendientes = nube.pending_salesmen() or []
    except NubeError as e:
        auditoria.evento("vendedores", "error", f"No se pudieron leer los vendedores de la web: {e}",
                         ciclo_id=ciclo_id, direccion=DIR)
        stats["errores"] += 1
        return stats
    stats["pendientes"] = len(pendientes)
    cur = fb_conn.cursor()
    for v in pendientes:
        ref = f"VEND {v['code']}"
        try:
            creado = grabar(cur, v)
            if dry_run:
                fb_conn.rollback()
                auditoria.evento("vendedores", "info", f"Simulación: se {'crearía' if creado else 'actualizaría'} "
                                 f"el vendedor {v['code']} {v['name']}", ciclo_id=ciclo_id, direccion=DIR, referencia=ref)
                continue
            fb_conn.commit()
        except Exception as e:
            fb_conn.rollback()
            stats["errores"] += 1
            msg = f"No se pudo grabar el vendedor {v['code']} en SAI: {e}"
            if auditoria.get_estado(f"error_vendedor:{v['code']}") != msg:  # el mismo error no se repite
                auditoria.evento("vendedores", "error", msg, ciclo_id=ciclo_id, direccion=DIR, referencia=ref)
                auditoria.set_estado(f"error_vendedor:{v['code']}", msg)
            try:
                nube.report_salesman(v["code"], False, msg)
            except NubeError:
                pass
            continue
        auditoria.set_estado(f"error_vendedor:{v['code']}", None)
        try:
            nube.report_salesman(v["code"], True)
        except NubeError as e:
            auditoria.evento("vendedores", "error", f"Vendedor {v['code']} grabado en SAI, pero no se pudo confirmar "
                             f"en la web: {e}. Se confirma en el siguiente ciclo.", ciclo_id=ciclo_id, direccion=DIR,
                             referencia=ref)
            continue
        stats["migrados"] += 1
        auditoria.evento("vendedores", "ok", f"Vendedor {v['code']} {v['name']} {'creado' if creado else 'actualizado'} en SAI",
                         ciclo_id=ciclo_id, direccion=DIR, referencia=ref)
    return stats
