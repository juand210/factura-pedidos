"""Conexión y utilidades de Firebird (SAI Open).

Basado en el sincronizador de app-pedidos, que ya graba facturas igual que SAI.
"""
import os
import unicodedata
from datetime import date, datetime

import fdb

from config import BASE_DIR

STRING_TYPES = {14, 37}       # CHAR, VARCHAR
TRIGGER_FILLED = {"CONTEO"}   # columnas que llenan los triggers
FECHA_VACIA = datetime(1899, 12, 30)          # fechas "vacías" que SAI guarda en sus facturas
FECHA_VACIA_PERIODO = datetime(1899, 12, 31)

_dll_loaded = None


class PermanentError(Exception):
    """Dato o configuración que no se arregla reintentando (falta un tercero, ítem, tipo, ...)."""


def load_client(fbclient_path: str) -> None:
    global _dll_loaded
    path = fbclient_path if os.path.isabs(fbclient_path) else os.path.join(BASE_DIR, fbclient_path)
    if _dll_loaded == path:
        return
    if not os.path.exists(path):
        raise PermanentError(f"No se encontró fbclient.dll en {path}")
    fdb.load_api(os.path.abspath(path))
    _dll_loaded = path


def format_dsn(db_path: str) -> str:
    """'C:\\bd\\X.FDB' -> 'localhost:C:\\bd\\X.FDB'; acepta 'servidor:ruta' y rutas UNC."""
    path = (db_path or "").strip().strip('"').strip("'")
    if path.startswith("\\\\") or path.startswith("//"):
        clean = path[2:].replace("/", "\\")
        host, rest = clean.split("\\", 1) if "\\" in clean else (clean, "")
        if len(rest) >= 2 and rest[1] == "$":
            rest = rest[0] + ":" + rest[2:]
        return f"{host}:{rest}" if rest else host
    if len(path) >= 2 and path[1] == ":":
        return f"localhost:{path}"
    if ":" in path:
        return path
    return f"localhost:{path}"


def connect(fb_cfg: dict):
    load_client(fb_cfg.get("fbclient_path") or "fbclient.dll")
    return fdb.connect(
        dsn=format_dsn(fb_cfg["db_path"]),
        user=fb_cfg.get("user") or "SYSDBA",
        password=fb_cfg.get("password") or "",
        charset=fb_cfg.get("charset") or "NONE",
    )


def probar(fb_cfg: dict) -> dict:
    """Conecta y devuelve versión y cantidad de registros de las tablas que usa el migrador."""
    con = connect(fb_cfg)
    try:
        cur = con.cursor()
        cur.execute("SELECT rdb$get_context('SYSTEM', 'ENGINE_VERSION') FROM rdb$database")
        version = cur.fetchone()[0]
        conteos = {}
        for tabla in ("CUST", "ITEM", "FOR_PAGO", "OE", "OEDET", "PAGOS", "TIPDOC", "PEDIDOE", "PEDIDOD", "SHIPTO", "CARPRO"):
            try:
                cur.execute(f"SELECT COUNT(*) FROM {tabla}")
                conteos[tabla] = cur.fetchone()[0]
            except fdb.DatabaseError:
                conteos[tabla] = None  # la tabla no existe
        con.commit()
        return {"version": version, "tablas": conteos}
    finally:
        con.close()


def opciones(fb_cfg: dict) -> dict:
    """Listas para el formulario: tipos de factura y de pedido (TIPDOC) y formas de pago (FOR_PAGO)."""
    con = connect(fb_cfg)
    try:
        cur = con.cursor()
        cur.execute("SELECT TRIM(CLASE), TRIM(DESCRIPCION), CONSECUTIVO, S FROM TIPDOC WHERE TIPO = 'FA' ORDER BY CLASE")
        tipos = [{"codigo": r[0], "descripcion": text(r[1]), "consecutivo": r[2], "sucursal": r[3]} for r in cur.fetchall()]
        cur.execute("SELECT TRIM(CLASE), TRIM(DESCRIPCION), CONSECUTIVO, S FROM TIPDOC WHERE TIPO = 'PE' ORDER BY CLASE")
        tipos_pedido = [{"codigo": r[0], "descripcion": text(r[1]), "consecutivo": r[2], "sucursal": r[3]} for r in cur.fetchall()]
        cur.execute("SELECT CONCEPTO, TRIM(DESCRIPCION), TRIM(CLASE), DIAS FROM FOR_PAGO WHERE NUM_CUOTA = 1 ORDER BY CONCEPTO")
        formas = [{"concepto": r[0], "descripcion": text(r[1]), "clase": r[2], "dias": r[3]} for r in cur.fetchall()]
        con.commit()
        return {"tipos_documento": tipos, "tipos_pedido": tipos_pedido, "formas_pago": formas}
    finally:
        con.close()


# ── Texto ─────────────────────────────────────────────────────────────────────

def text(value) -> str:
    """Valor leído de Firebird -> str sin espacios de relleno (CHAR)."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("cp1252", errors="replace")
    return str(value).strip()


def fb_text(value: str) -> str:
    """SAI guarda texto en Windows-1252: lo que no cabe (p.ej. emojis) se reemplaza en vez de fallar."""
    try:
        value.encode("cp1252")
        return value
    except UnicodeEncodeError:
        out = []
        for ch in value:
            try:
                ch.encode("cp1252")
                out.append(ch)
            except UnicodeEncodeError:
                out.append(unicodedata.normalize("NFKC", ch).encode("cp1252", errors="replace").decode("cp1252"))
        return "".join(out)


# ── Inserción tolerante al esquema ────────────────────────────────────────────

class Schema:
    """Cache de metadatos de columnas (tipo, longitud, NOT NULL, default) por tabla."""

    def __init__(self, cur):
        self.cur = cur
        self._cache = {}

    def columns(self, table: str) -> dict:
        if table not in self._cache:
            self.cur.execute("""
                SELECT TRIM(rf.RDB$FIELD_NAME), f.RDB$FIELD_TYPE,
                       COALESCE(f.RDB$CHARACTER_LENGTH, f.RDB$FIELD_LENGTH),
                       COALESCE(rf.RDB$NULL_FLAG, f.RDB$NULL_FLAG, 0),
                       IIF(rf.RDB$DEFAULT_SOURCE IS NULL AND f.RDB$DEFAULT_SOURCE IS NULL, 0, 1)
                FROM RDB$RELATION_FIELDS rf
                JOIN RDB$FIELDS f ON f.RDB$FIELD_NAME = rf.RDB$FIELD_SOURCE
                WHERE rf.RDB$RELATION_NAME = ?
            """, (table,))
            self._cache[table] = {
                r[0]: {"type": r[1], "length": r[2], "not_null": r[3] == 1, "has_default": r[4] == 1}
                for r in self.cur.fetchall()
            }
            if not self._cache[table]:
                raise PermanentError(f"La tabla {table} no existe en Firebird")
        return self._cache[table]

    def has_table(self, table: str) -> bool:
        try:
            self.columns(table)
            return True
        except PermanentError:
            return False

    def has(self, table: str, column: str) -> bool:
        return self.has_table(table) and column.upper() in self.columns(table)

    def first(self, table: str, *candidates: str) -> str | None:
        """Primera columna de la lista que existe en la tabla (los esquemas de SAI varían por versión)."""
        cols = self.columns(table) if self.has_table(table) else {}
        return next((c for c in candidates if c.upper() in cols), None)


def insert(cur, schema: Schema, table: str, row: dict) -> None:
    """
    INSERT que ignora claves que no son columnas, trunca textos a su longitud, convierte ""
    en NULL en columnas no texto y rellena con ''/0 las NOT NULL sin default que falten.
    """
    cols = schema.columns(table)
    data = {}
    for key, val in row.items():
        meta = cols.get(key.upper())
        if meta is None:
            continue
        is_str = meta["type"] in STRING_TYPES
        if isinstance(val, str):
            val = fb_text(val)
            if not is_str and val == "":
                val = None
            elif is_str and meta["length"] and len(val) > meta["length"]:
                val = val[:meta["length"]]
        data[key.upper()] = val

    for name, meta in cols.items():
        if meta["not_null"] and not meta["has_default"] and data.get(name) is None and name not in TRIGGER_FILLED:
            data[name] = "" if meta["type"] in STRING_TYPES else 0

    names = list(data)
    sql = f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})"
    try:
        cur.execute(sql, [data[n] for n in names])
    except Exception as e:
        raise RuntimeError(f"INSERT {table}: {e}") from e


def fetch_one(cur, sql: str, params=()):
    cur.execute(sql, params)
    row = cur.fetchone()
    if row is None:
        return None
    return tuple(v.strip() if isinstance(v, str) else v for v in row)


def clamp_smallint(n) -> int:
    return max(-32768, min(32767, int(n or 0)))


def to_datetime(value) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    return datetime.fromisoformat(str(value))


def numero_a_letras(amount) -> str:
    """5000 -> 'CINCO MIL PESOS M/CTE'"""
    units = ["", "UN", "DOS", "TRES", "CUATRO", "CINCO", "SEIS", "SIETE", "OCHO", "NUEVE",
             "DIEZ", "ONCE", "DOCE", "TRECE", "CATORCE", "QUINCE", "DIECISEIS", "DIECISIETE",
             "DIECIOCHO", "DIECINUEVE"]
    tens = ["", "", "VEINTE", "TREINTA", "CUARENTA", "CINCUENTA", "SESENTA", "SETENTA", "OCHENTA", "NOVENTA"]
    hundreds = ["", "CIENTO", "DOSCIENTOS", "TRESCIENTOS", "CUATROCIENTOS", "QUINIENTOS",
                "SEISCIENTOS", "SETECIENTOS", "OCHOCIENTOS", "NOVECIENTOS"]
    veinti = ["", "VEINTIUN", "VEINTIDOS", "VEINTITRES", "VEINTICUATRO", "VEINTICINCO",
              "VEINTISEIS", "VEINTISIETE", "VEINTIOCHO", "VEINTINUEVE"]

    def below_hundred(n):
        if n < 20:
            return units[n]
        if n == 20:
            return "VEINTE"
        if n < 30:
            return veinti[n - 20]
        return tens[n // 10] + (" Y " + units[n % 10] if n % 10 else "")

    def below_thousand(n):
        if n == 100:
            return "CIEN"
        if n < 100:
            return below_hundred(n)
        rem = n % 100
        return hundreds[n // 100] + (" " + below_hundred(rem) if rem else "")

    def convert(n):
        if n == 0:
            return "CERO"
        parts = []
        if n >= 1_000_000_000:
            b, n = divmod(n, 1_000_000_000)
            parts.append("MIL MILLONES" if b == 1 else convert(b) + " MIL MILLONES")
        if n >= 1_000_000:
            m, n = divmod(n, 1_000_000)
            parts.append("UN MILLON" if m == 1 else convert(m) + " MILLONES")
        if n >= 1000:
            t, n = divmod(n, 1000)
            parts.append("MIL" if t == 1 else below_thousand(t) + " MIL")
        if n > 0:
            parts.append(below_thousand(n))
        return " ".join(parts)

    return convert(int(round(float(amount or 0)))) + " PESOS M/CTE"
