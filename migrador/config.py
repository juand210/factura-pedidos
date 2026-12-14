"""Configuración del migrador (config.json junto a este archivo).

Las claves (Firebird y API de la nube) se guardan cifradas con DPAPI de Windows
a nivel de equipo: el archivo copiado a otro servidor no sirve para leerlas.
"""
import base64
import copy
import json
import logging
import os
import sys
import threading

# Carpeta de config.json, migrador.db, ui\ y fbclient.dll: la del .exe compilado (PyInstaller) o la de este archivo
BASE_DIR = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

logger = logging.getLogger("migrador")

# (sección, campo) que se cifran y nunca se devuelven al formulario
SECRET_FIELDS = [("firebird", "password"), ("nube", "api_key")]

# Precios de venta de ITEM que se suben a la web (el vendedor elige la lista al facturar)
PRICE_LISTS = [("PRICE", "Precio de venta"), ("PRICE1", "Lista 1"), ("PRICE2", "Lista 2"),
               ("PRICE3", "Lista 3"), ("PRICE4", "Lista 4"), ("PRICE5", "Lista 5")]

DEFAULTS = {
    "nube": {
        "url": "http://localhost:8000",
        "api_key": "",
    },
    "firebird": {
        "db_path": r"D:\Bases\BINARIO SALUD.FDB",
        "user": "SYSDBA",
        "password": "",
        "charset": "NONE",
        "fbclient_path": "fbclient.dll",
    },
    "migracion": {
        "activo": True,
        "intervalo_segundos": 60,
        # Firebird -> nube
        "clientes": True,
        "items": True,
        "formas_pago": True,
        "solo_clientes": True,          # CUST.CLIENTE = True
        "existencias": True,            # SUM(ITEMACT.QTY) por ítem -> items.stock (cada 20 s, solo lo que cambió)
        # Valores por defecto de los parámetros de SAI. Se configuran en la web (Configuración) y el
        # migrador los recibe en cada ciclo (GET /api/sync/settings); estos solo aplican si la web no los tiene.
        "bodegas_existencias": [],      # vacío = todas las bodegas
        "campo_precio": "PRICE",        # precio de venta del ítem que propone la web (editable al facturar)
        "clases_credito": ["CR"],       # FOR_PAGO.CLASE que son crédito (forma de pago del saldo en la web)
        "vendedores": True,             # VENDEDOR <-> web (los creados o cambiados en la web se graban en SAI)
        "usuarios_facturacion": True,   # FATIPDOC -> web (cada usuario web se asocia a uno)
        "empresa": True,                # SYS -> web (nombre, NIT y datos de la empresa)
        "sucursales": True,             # SHIPTO -> web (direcciones de envío del pedido)
        "cartera": True,                # CARPRO con saldo -> web (se ve al hacer el pedido)
        # nube -> Firebird
        "pedidos": True,                # pedidos web -> PEDIDOE / PEDIDOD (antes que las facturas)
        "tipo_pedido": "PE",            # TIPDOC.CLASE con el que se graban los pedidos (TIPO = 'PE')
        "clase_pedido": "NEGOCIO",      # PEDIDOE.TIPO_PEDIDO: la pantalla "Pedidos para Negocio" de SAI
        "usuario_ingreso": "SAI",       # PEDIDOE.ID_USUARIO (usuario con que se entra a SAI)
        "facturas": True,
        "tipo_documento": "F1",         # TIPDOC.CLASE con el que se graban las facturas
        "mover_inventario": True,       # ITEMACT (kardex) como una factura de SAI (los pedidos no lo mueven)
        "validar_existencias": True,    # no graba la factura si SAI no tiene existencias del ítem
        "usuario_default": "ADMIN",     # solo si el tipo no está en FATIPDOC
        "bodega_default": "01",         # solo si el tipo no está en FATIPDOC
        "tipo_cartera_default": "CC",
    },
    "web": {
        "puerto": 8790,
    },
}

_lock = threading.Lock()


# ── DPAPI ─────────────────────────────────────────────────────────────────────

def _protect(text: str) -> str:
    if not text:
        return ""
    try:
        import win32crypt

        blob = win32crypt.CryptProtectData(text.encode("utf-8"), "migrador", None, None, None, 0x04)  # LOCAL_MACHINE
        return "dpapi:" + base64.b64encode(blob).decode("ascii")
    except ImportError:  # sin pywin32 (solo desarrollo): queda ofuscado, no cifrado
        logger.warning("pywin32 no está instalado: las claves se guardan sin cifrar")
        return "b64:" + base64.b64encode(text.encode("utf-8")).decode("ascii")


def _unprotect(value: str) -> str:
    if not value:
        return ""
    if value.startswith("dpapi:"):
        import win32crypt

        return win32crypt.CryptUnprotectData(base64.b64decode(value[6:]), None, None, None, 0)[1].decode("utf-8")
    if value.startswith("b64:"):
        return base64.b64decode(value[4:]).decode("utf-8")
    return value  # texto plano escrito a mano en config.json: se cifra al guardar


# ── Carga / guardado ──────────────────────────────────────────────────────────

def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, val in (override or {}).items():
        if isinstance(val, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], val)
        else:
            out[key] = val
    return out


def load() -> dict:
    """Configuración completa con las claves en claro (solo para uso interno)."""
    with _lock:
        raw = {}
        if os.path.exists(CONFIG_PATH):
            with open(CONFIG_PATH, encoding="utf-8") as f:
                raw = json.load(f)
        cfg = _merge(DEFAULTS, raw)
        for section, field in SECRET_FIELDS:
            try:
                cfg[section][field] = _unprotect(cfg[section].get(field, ""))
            except Exception:
                logger.error(f"No se pudo descifrar {section}.{field}: vuelva a escribir la clave en el formulario")
                cfg[section][field] = ""
        return cfg


def save(cfg: dict) -> None:
    with _lock:
        data = copy.deepcopy(cfg)
        for section, field in SECRET_FIELDS:
            data[section][field] = _protect(data[section].get(field, ""))
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, CONFIG_PATH)


def public_view(cfg: dict) -> dict:
    """Lo que ve el formulario: sin claves, solo si están configuradas."""
    data = copy.deepcopy(cfg)
    for section, field in SECRET_FIELDS:
        data[section][f"{field}_configurada"] = bool(data[section].get(field))
        data[section][field] = ""
    return data


def validate(cfg: dict) -> list[str]:
    errors = []
    url = (cfg["nube"].get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        errors.append("La URL de la nube debe empezar por http:// o https://")
    m = cfg["migracion"]
    if not 10 <= int(m.get("intervalo_segundos") or 0) <= 86400:
        errors.append("El intervalo debe estar entre 10 y 86400 segundos")
    if not 1024 <= int(cfg["web"].get("puerto") or 0) <= 65535:
        errors.append("El puerto del formulario debe estar entre 1024 y 65535")
    return errors


def is_ready(cfg: dict) -> list[str]:
    """Qué falta para poder migrar."""
    missing = []
    if not cfg["firebird"].get("db_path"):
        missing.append("ruta de la base Firebird")
    if not cfg["firebird"].get("password"):
        missing.append("clave de Firebird")
    if not cfg["nube"].get("api_key"):
        missing.append("API key de la nube")
    return missing
