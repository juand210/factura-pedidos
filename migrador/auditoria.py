"""Log de auditoría del migrador (SQLite local: migrador.db).

  ciclos  : una fila por ejecución, con su resumen
  eventos : qué se hizo con cada catálogo / factura y el resultado
"""
import json
import os
import sqlite3
import threading
from datetime import datetime

from config import BASE_DIR

DB_PATH = os.path.join(BASE_DIR, "migrador.db")
MAX_EVENTOS = 50_000
MAX_CICLOS = 5_000

_lock = threading.Lock()

CATEGORIAS = {
    "clientes": "Clientes (CUST)",
    "items": "Ítems (ITEM)",
    "formas_pago": "Formas de pago (FOR_PAGO)",
    "existencias": "Existencias (ITEMACT)",
    "facturas": "Facturas (OE/OEDET/PAGOS)",
    "conexion": "Conexión",
    "configuracion": "Configuración",
    "servicio": "Servicio",
}


def _now() -> str:
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init() -> None:
    with _lock, _conn() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS ciclos (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                inicio      TEXT NOT NULL,
                fin         TEXT,
                origen      TEXT NOT NULL,          -- automatico | manual
                estado      TEXT NOT NULL,          -- ejecutando | ok | con_errores | fallido
                resumen     TEXT,
                datos       TEXT                    -- JSON con contadores
            );
            CREATE TABLE IF NOT EXISTS eventos (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha       TEXT NOT NULL,
                ciclo_id    INTEGER,
                categoria   TEXT NOT NULL,
                direccion   TEXT,                   -- firebird->nube | nube->firebird
                referencia  TEXT,                   -- FV-000001, F1-749, ...
                resultado   TEXT NOT NULL,          -- ok | error | omitido | info
                mensaje     TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS ix_eventos_fecha ON eventos (fecha);
            CREATE INDEX IF NOT EXISTS ix_eventos_cat ON eventos (categoria, resultado);
            -- Estado interno: hash del último envío de cada catálogo y último error por factura
            CREATE TABLE IF NOT EXISTS estado (
                clave TEXT PRIMARY KEY,
                valor TEXT
            );
        """)


def evento(categoria: str, resultado: str, mensaje: str, *, ciclo_id=None, direccion=None, referencia=None) -> None:
    with _lock, _conn() as c:
        cur = c.execute(
            "INSERT INTO eventos (fecha, ciclo_id, categoria, direccion, referencia, resultado, mensaje) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (_now(), ciclo_id, categoria, direccion, referencia, resultado, mensaje[:4000]),
        )
        if cur.lastrowid % 500 == 0:
            c.execute("DELETE FROM eventos WHERE id <= ?", (cur.lastrowid - MAX_EVENTOS,))


def iniciar_ciclo(origen: str) -> int:
    with _lock, _conn() as c:
        cur = c.execute("INSERT INTO ciclos (inicio, origen, estado) VALUES (?, ?, 'ejecutando')", (_now(), origen))
        c.execute("DELETE FROM ciclos WHERE id <= ?", (cur.lastrowid - MAX_CICLOS,))
        return cur.lastrowid


def cerrar_ciclo(ciclo_id: int, estado: str, resumen: str, datos: dict) -> None:
    with _lock, _conn() as c:
        c.execute(
            "UPDATE ciclos SET fin = ?, estado = ?, resumen = ?, datos = ? WHERE id = ?",
            (_now(), estado, resumen, json.dumps(datos, ensure_ascii=False), ciclo_id),
        )


def get_estado(clave: str) -> str | None:
    with _lock, _conn() as c:
        row = c.execute("SELECT valor FROM estado WHERE clave = ?", (clave,)).fetchone()
        return row["valor"] if row else None


def set_estado(clave: str, valor: str | None) -> None:
    with _lock, _conn() as c:
        if valor is None:
            c.execute("DELETE FROM estado WHERE clave = ?", (clave,))
        else:
            c.execute("INSERT OR REPLACE INTO estado (clave, valor) VALUES (?, ?)", (clave, valor))


# ── Consultas para el formulario ──────────────────────────────────────────────

def consultar_eventos(categoria=None, resultado=None, texto=None, desde=None, hasta=None, limit=50, offset=0) -> dict:
    where, params = [], []
    if categoria:
        where.append("categoria = ?")
        params.append(categoria)
    if resultado:
        where.append("resultado = ?")
        params.append(resultado)
    if texto:
        where.append("(mensaje LIKE ? OR referencia LIKE ?)")
        params += [f"%{texto}%", f"%{texto}%"]
    if desde:
        where.append("fecha >= ?")
        params.append(desde)
    if hasta:
        where.append("fecha < date(?, '+1 day')")
        params.append(hasta)
    sql_where = ("WHERE " + " AND ".join(where)) if where else ""
    with _lock, _conn() as c:
        total = c.execute(f"SELECT COUNT(*) FROM eventos {sql_where}", params).fetchone()[0]
        rows = c.execute(
            f"SELECT * FROM eventos {sql_where} ORDER BY id DESC LIMIT ? OFFSET ?", params + [limit, offset]
        ).fetchall()
    return {"total": total, "items": [dict(r) for r in rows]}


def ultimos_ciclos(limit=10) -> list[dict]:
    with _lock, _conn() as c:
        rows = c.execute("SELECT * FROM ciclos ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["datos"] = json.loads(d["datos"]) if d["datos"] else {}
        out.append(d)
    return out


def resumen_hoy() -> dict:
    hoy = datetime.now().date().isoformat()
    with _lock, _conn() as c:
        ciclos = c.execute("SELECT COUNT(*) FROM ciclos WHERE inicio >= ?", (hoy,)).fetchone()[0]
        facturas = c.execute(
            "SELECT COUNT(*) FROM eventos WHERE fecha >= ? AND categoria = 'facturas' AND resultado = 'ok'", (hoy,)
        ).fetchone()[0]
        errores = c.execute("SELECT COUNT(*) FROM eventos WHERE fecha >= ? AND resultado = 'error'", (hoy,)).fetchone()[0]
    return {"ciclos": ciclos, "facturas": facturas, "errores": errores}
