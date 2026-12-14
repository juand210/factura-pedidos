"""Formulario local del migrador (solo http://127.0.0.1:<puerto>).

Seguridad: escucha únicamente en 127.0.0.1, valida la cabecera Host (evita DNS
rebinding) y las peticiones POST deben ser JSON con la cabecera X-Migrador, que un
sitio web externo no puede enviar sin permiso CORS (que no se concede).
"""
import json
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import auditoria
import config
import firebird
from api_nube import NubeClient, NubeError
from config import BASE_DIR

logger = logging.getLogger("migrador")
UI_FILE = os.path.join(BASE_DIR, "ui", "index.html")
MAX_BODY = 64 * 1024


def _merge_form(cfg: dict, form: dict) -> tuple[dict, list[str]]:
    """Aplica al config lo que llegó del formulario. Las claves vacías conservan la guardada."""
    cambios = []
    for section in ("nube", "firebird", "migracion", "web"):
        for key, value in (form.get(section) or {}).items():
            if key not in cfg[section] or key.endswith("_configurada"):
                continue
            if (section, key) in config.SECRET_FIELDS:
                if value:
                    cfg[section][key] = value
                    cambios.append(f"{section}.{key}")
                continue
            current = cfg[section][key]
            if isinstance(current, bool):
                value = bool(value)
            elif isinstance(current, int):
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    pass
            elif isinstance(current, list) and isinstance(value, str):  # "CR, XX" -> ["CR", "XX"]
                value = [v.strip().upper() for v in value.split(",") if v.strip()]
            elif isinstance(value, str):
                value = value.strip()
            if value != current:
                cfg[section][key] = value
                cambios.append(f"{section}.{key}")
    return cfg, cambios


class Handler(BaseHTTPRequestHandler):
    server_version = "Migrador/1.0"
    motor = None  # se asigna al iniciar

    def log_message(self, fmt, *args):  # sin ruido en consola
        pass

    # ── utilidades ────────────────────────────────────────────────────────────
    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0].strip("[]").lower()
        return host in ("127.0.0.1", "localhost", "::1")

    def _send(self, status: int, body: bytes, ctype: str):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self' data:")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data):
        self._send(status, json.dumps(data, ensure_ascii=False, default=str).encode("utf-8"), "application/json; charset=utf-8")

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ValueError("Petición demasiado grande")
        return json.loads(self.rfile.read(length) or b"{}")

    # ── GET ───────────────────────────────────────────────────────────────────
    def do_GET(self):
        if not self._host_ok():
            return self._json(403, {"detail": "Host no permitido"})
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path in ("/", "/index.html"):
                with open(UI_FILE, "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            if url.path == "/api/config":
                return self._json(200, config.public_view(config.load()))
            if url.path == "/api/estado":
                return self._json(200, {**self.motor.estado, "hoy": auditoria.resumen_hoy(),
                                        "faltantes": config.is_ready(config.load())})
            if url.path == "/api/auditoria":
                limit = min(max(int(q.get("limit", 50)), 1), 200)
                offset = max(int(q.get("offset", 0)), 0)
                data = auditoria.consultar_eventos(q.get("categoria"), q.get("resultado"), q.get("texto"),
                                                   q.get("desde"), q.get("hasta"), limit, offset)
                return self._json(200, {**data, "categorias": auditoria.CATEGORIAS})
            if url.path == "/api/ciclos":
                return self._json(200, auditoria.ultimos_ciclos(int(q.get("limit", 10))))
            return self._json(404, {"detail": "No encontrado"})
        except Exception as e:
            logger.exception("Error en GET %s", url.path)
            return self._json(500, {"detail": str(e)})

    # ── POST ──────────────────────────────────────────────────────────────────
    def do_POST(self):
        if not self._host_ok():
            return self._json(403, {"detail": "Host no permitido"})
        if self.headers.get("X-Migrador") != "1" or "application/json" not in (self.headers.get("Content-Type") or ""):
            return self._json(403, {"detail": "Petición no permitida"})
        path = urlparse(self.path).path
        try:
            body = self._body()
            if path == "/api/config":
                cfg, cambios = _merge_form(config.load(), body)
                errores = config.validate(cfg)
                if errores:
                    return self._json(422, {"detail": "\n".join(errores)})
                config.save(cfg)
                if cambios:
                    auditoria.evento("configuracion", "info", "Configuración actualizada: " + ", ".join(cambios))
                    self.motor.recargar()
                return self._json(200, {"ok": True, "cambios": cambios, "config": config.public_view(cfg)})

            if path == "/api/probar/firebird":
                cfg, _ = _merge_form(config.load(), body)  # prueba lo escrito en el formulario, sin guardar
                try:
                    info = firebird.probar(cfg["firebird"])
                    opciones = firebird.opciones(cfg["firebird"])
                    return self._json(200, {"ok": True, **info, **opciones})
                except Exception as e:
                    return self._json(200, {"ok": False, "detail": str(e)})

            if path == "/api/probar/nube":
                cfg, _ = _merge_form(config.load(), body)
                try:
                    info = NubeClient(cfg["nube"]["url"], cfg["nube"]["api_key"], timeout=15).ping()
                    return self._json(200, {"ok": True, **info})
                except NubeError as e:
                    return self._json(200, {"ok": False, "detail": str(e)})

            if path == "/api/ejecutar":
                ok = self.motor.ejecutar_ahora(forzar_catalogos=bool(body.get("forzar_catalogos")))
                if ok:
                    auditoria.evento("servicio", "info", "Ejecución manual solicitada desde el formulario")
                return self._json(200 if ok else 409, {"ok": ok, "detail": None if ok else "Ya hay un ciclo en ejecución"})
            return self._json(404, {"detail": "No encontrado"})
        except (ValueError, json.JSONDecodeError) as e:
            return self._json(400, {"detail": str(e)})
        except Exception as e:
            logger.exception("Error en POST %s", path)
            return self._json(500, {"detail": str(e)})


class WebServer:
    def __init__(self, motor, puerto: int):
        Handler.motor = motor
        self.httpd = ThreadingHTTPServer(("127.0.0.1", puerto), Handler)
        self.httpd.daemon_threads = True
        self.puerto = puerto
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self.httpd.serve_forever, name="web", daemon=True)
        self._thread.start()
        logger.info(f"Formulario del migrador: http://127.0.0.1:{self.puerto}")

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
