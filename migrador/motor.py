"""Ciclo de migración: cada N segundos (o al pulsar "Ejecutar ahora").

  1. Verifica la conexión con la nube y con Firebird.
  2. Firebird -> nube: clientes, ítems, formas de pago.
  3. Nube -> Firebird: pedidos pendientes (PEDIDOE/PEDIDOD) y luego facturas, para que una
     factura que carga un pedido lo encuentre ya en SAI.
"""
import logging
import threading
import time
from datetime import datetime, timedelta

import auditoria
import catalogos
import config
import facturas
import firebird
import inventario
import pedidos
import vendedores
from api_nube import NubeClient, NubeError

logger = logging.getLogger("migrador")

# Los errores de conexión repetidos se registran como máximo cada 30 minutos
REPETIR_ERROR_CADA = timedelta(minutes=30)
EXISTENCIAS_CADA = 20  # segundos entre actualizaciones del "Disponible" (solo ítems que cambiaron)


def destino_de(cfg: dict, esquema: str | None) -> str:
    """Identifica a dónde se envían los datos: URL del backend + esquema que reporta."""
    return f"{cfg['nube']['url'].strip().rstrip('/').lower()}|{esquema or '?'}"


class Motor:
    def __init__(self):
        self._stop = threading.Event()
        self._trigger = threading.Event()
        self._forzar = False
        self._recargar = False
        self._lock = threading.Lock()
        self._thread = None
        self.estado = {
            "estado": "iniciando",      # esperando | ejecutando | detenido | sin_configurar
            "mensaje": "",
            "ultimo_ciclo": None,
            "proximo_ciclo": None,
            "iniciado": datetime.now().isoformat(sep=" ", timespec="seconds"),
        }
        self._ultimo_error = {}  # clave -> (mensaje, fecha)
        self._web = {}           # parámetros de SAI leídos de la web (Configuración)

    # ── hilo ──────────────────────────────────────────────────────────────────
    def start(self):
        self._thread = threading.Thread(target=self._loop, name="motor", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._trigger.set()
        if self._thread:
            self._thread.join(timeout=60)
        self.estado["estado"] = "detenido"

    def ejecutar_ahora(self, forzar_catalogos: bool = False) -> bool:
        if self._lock.locked():
            return False
        self._forzar = forzar_catalogos
        self._trigger.set()
        return True

    def recargar(self):
        """La configuración cambió: se vuelve a evaluar ya (sin esperar el intervalo)."""
        self._recargar = True
        self._trigger.set()

    def _loop(self):
        auditoria.evento("servicio", "info", "Migrador iniciado")
        while not self._stop.is_set():
            cfg = config.load()
            m = cfg["migracion"]
            manual = self._trigger.is_set() and not self._recargar
            self._recargar = False
            self._trigger.clear()
            faltan = config.is_ready(cfg)
            if faltan:
                self.estado.update(estado="sin_configurar", mensaje="Falta configurar: " + ", ".join(faltan))
            elif m.get("activo", True) or manual:
                self.ejecutar_ciclo(cfg, "manual" if manual else "automatico", forzar=self._forzar)
                self._forzar = False
            else:
                self.estado.update(estado="pausado", mensaje="La migración automática está desactivada")

            espera = max(10, int(m.get("intervalo_segundos") or 60))
            proximo = datetime.now() + timedelta(seconds=espera)
            self.estado["proximo_ciclo"] = proximo.isoformat(sep=" ", timespec="seconds") if m.get("activo", True) else None
            if self.estado["estado"] == "ejecutando":
                self.estado["estado"] = "esperando"
            self._esperar(proximo)
        auditoria.evento("servicio", "info", "Migrador detenido")

    def _esperar(self, proximo: datetime):
        """Espera al siguiente ciclo completo; entre tanto actualiza existencias cada pocos segundos."""
        while not self._stop.is_set():
            cfg = config.load()
            m = cfg["migracion"]
            restante = (proximo - datetime.now()).total_seconds()
            if restante <= 0:
                return
            existencias = m.get("existencias", True) and m.get("activo", True) and not config.is_ready(cfg)
            paso = min(restante, EXISTENCIAS_CADA) if existencias else restante
            if self._trigger.wait(timeout=paso):
                return  # ejecución manual o cambio de configuración
            if existencias and (proximo - datetime.now()).total_seconds() > 2:
                self.sincronizar_existencias(cfg)

    def sincronizar_existencias(self, cfg: dict):
        """Solo existencias (SUM(ITEMACT.QTY)): rápido, sin abrir un ciclo en la auditoría."""
        if not self._lock.acquire(blocking=False):
            return
        fb = None
        try:
            nube = NubeClient(cfg["nube"]["url"], cfg["nube"]["api_key"], timeout=20)
            destino = destino_de(cfg, nube.ping().get("schema"))
            fb = firebird.connect(cfg["firebird"])
            res = inventario.sincronizar(fb, nube, {**cfg["migracion"], **self._web}, destino=destino)
            self._ultimo_error.pop("existencias", None)
            if res["enviados"]:
                self.estado["ultimas_existencias"] = {"fecha": datetime.now().isoformat(sep=" ", timespec="seconds"),
                                                      "enviados": res["enviados"]}
        except Exception as e:
            self._error_conexion("existencias", f"Existencias: {e}", None)
        finally:
            if fb is not None:
                try:
                    fb.close()
                except Exception:
                    pass
            self._lock.release()

    # ── ciclo ─────────────────────────────────────────────────────────────────
    def _error_conexion(self, clave: str, mensaje: str, ciclo_id: int):
        previo = self._ultimo_error.get(clave)
        ahora = datetime.now()
        if previo is None or previo[0] != mensaje or ahora - previo[1] > REPETIR_ERROR_CADA:
            auditoria.evento("conexion", "error", mensaje, ciclo_id=ciclo_id)
            self._ultimo_error[clave] = (mensaje, ahora)

    def ejecutar_ciclo(self, cfg: dict, origen: str, forzar: bool = False, dry_run: bool = False) -> dict:
        if not self._lock.acquire(blocking=False):
            return {"estado": "ocupado"}
        inicio = time.monotonic()
        self.estado.update(estado="ejecutando", mensaje="")
        ciclo_id = auditoria.iniciar_ciclo(origen)
        datos, estado, partes = {}, "ok", []
        fb = None
        try:
            m = cfg["migracion"]
            nube = NubeClient(cfg["nube"]["url"], cfg["nube"]["api_key"])
            try:
                info = nube.ping()
                datos["esquema_nube"] = info.get("schema")
                partes.append(f"empresa {info.get('tenant') or info.get('schema') or '?'}")  # a cuál empresa de la web se envía
                destino = destino_de(cfg, info.get("schema"))
                anterior = auditoria.get_estado("ultimo_destino")
                if anterior != destino:
                    # URL o esquema nuevos (p.ej. paso de pruebas a prod): se envía todo completo
                    url, esquema = destino.rsplit("|", 1)
                    msg = f"Destino nuevo: esquema '{esquema}' en {url}. Se envían todos los catálogos y existencias"
                    if anterior:
                        msg += f" (antes: esquema '{anterior.rsplit('|', 1)[-1]}' en {anterior.rsplit('|', 1)[0]})"
                    auditoria.evento("conexion", "info", msg, ciclo_id=ciclo_id)
                    auditoria.set_estado("ultimo_destino", destino)
                self._ultimo_error.pop("nube", None)
                # Parámetros de SAI configurados en la web: reemplazan los valores por defecto locales
                try:
                    self._web = nube.settings()
                except NubeError as e:
                    self._error_conexion("settings", f"No se pudo leer la configuración de la web: {e}", ciclo_id)
                m = {**m, **self._web}
            except NubeError as e:
                self._error_conexion("nube", f"Nube: {e}", ciclo_id)
                raise _CicloFallido(f"Sin conexión con la nube: {e}")
            try:
                fb = firebird.connect(cfg["firebird"])
                self._ultimo_error.pop("firebird", None)
            except Exception as e:
                self._error_conexion("firebird", f"Firebird: {e}", ciclo_id)
                raise _CicloFallido(f"Sin conexión con Firebird: {e}")

            if m.get("vendedores", True):
                # Primero los vendedores creados o cambiados en la web: así el catálogo que sigue ya los trae
                ven = vendedores.migrar(fb, nube, ciclo_id, dry_run=dry_run)
                datos["vendedores_web"] = ven
                if ven["errores"]:
                    estado = "con_errores"
                if ven["migrados"] or ven["errores"]:
                    partes.append(f"vendedores web: {ven['migrados']} grabados, {ven['errores']} con error")

            cat = catalogos.sincronizar(fb, nube, m, ciclo_id, forzar=forzar, destino=destino)
            datos["catalogos"] = cat
            for clave, res in cat.items():
                if res == "error":
                    estado = "con_errores"
                    partes.append(f"{clave}: error")
                elif isinstance(res, dict):
                    partes.append(f"{clave}: {res['nuevos']} nuevos, {res['actualizados']} act.")
            if cat and all(r == "sin cambios" for r in cat.values()):
                partes.append("catálogos sin cambios")

            if m.get("existencias", True):
                try:
                    exi = inventario.sincronizar(fb, nube, m, ciclo_id, forzar=forzar, destino=destino)
                    datos["existencias"] = exi
                    if exi["enviados"]:
                        partes.append(f"existencias: {exi['enviados']} act.")
                except Exception as e:
                    fb.rollback()
                    estado = "con_errores"
                    partes.append("existencias: error")
                    auditoria.evento("existencias", "error", f"Error actualizando existencias: {e}", ciclo_id=ciclo_id,
                                     direccion="firebird->nube")

            if m.get("pedidos", True):
                ped = pedidos.migrar(fb, nube, m, ciclo_id, dry_run=dry_run, destino=destino)
                datos["pedidos"] = ped
                if ped["errores"]:
                    estado = "con_errores"
                partes.append(f"pedidos: {ped['migrados']} migrados, {ped['errores']} con error")

            if m.get("facturas", True):
                fac = facturas.migrar(fb, nube, m, ciclo_id, dry_run=dry_run, destino=destino)
                datos["facturas"] = fac
                if fac["errores"]:
                    estado = "con_errores"
                partes.append(f"facturas: {fac['migradas']} migradas, {fac['errores']} con error")
        except _CicloFallido as e:
            estado = "fallido"
            partes = [str(e)]
        except Exception as e:
            logger.exception("Error inesperado en el ciclo")
            estado = "fallido"
            partes = [f"Error inesperado: {e}"]
            auditoria.evento("servicio", "error", f"Error inesperado en el ciclo: {e}", ciclo_id=ciclo_id)
        finally:
            if fb is not None:
                try:
                    fb.close()
                except Exception:
                    pass
            datos["duracion_s"] = round(time.monotonic() - inicio, 1)
            resumen = "; ".join(partes) or "Sin cambios"
            auditoria.cerrar_ciclo(ciclo_id, estado, resumen, datos)
            self.estado.update(
                estado="esperando",
                mensaje=resumen if estado != "ok" else "",
                ultimo_ciclo={"id": ciclo_id, "estado": estado, "resumen": resumen,
                              "fecha": datetime.now().isoformat(sep=" ", timespec="seconds")},
            )
            self._lock.release()
        logger.info(f"Ciclo {ciclo_id} ({origen}) {estado}: {resumen}")
        return {"ciclo": ciclo_id, "estado": estado, "resumen": resumen}


class _CicloFallido(Exception):
    pass
