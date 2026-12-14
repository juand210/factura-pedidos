"""Migrador SAI <-> Facturación web. Punto de entrada.

  python servicio.py consola     -> ejecuta en consola (Ctrl+C para salir)
  python servicio.py una-vez     -> un solo ciclo y termina
  python servicio.py simular     -> un ciclo sin grabar facturas en Firebird
  python servicio.py install|start|stop|remove   -> servicio de Windows (instalar.bat lo hace)

Compilado (MigradorSAI.exe, ver compilar.bat): los mismos comandos sin Python instalado,
p. ej.  MigradorSAI.exe consola  /  MigradorSAI.exe --startup auto install

El servicio se registra con el python.exe base y este script (no con pythonservice.exe),
y agrega las librerías del entorno virtual .venv: así funciona aunque Python esté
instalado solo para un usuario y sin depender del lanzador del venv.
"""
import os
import site
import sys

FROZEN = getattr(sys, "frozen", False)  # MigradorSAI.exe (PyInstaller): Python y librerías van adentro
BASE_DIR = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
_VENV_SITE = os.path.join(BASE_DIR, ".venv", "Lib", "site-packages")
if os.path.isdir(_VENV_SITE):
    site.addsitedir(_VENV_SITE)  # procesa pywin32.pth (DLLs de pywin32)
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import logging  # noqa: E402
import threading  # noqa: E402
from logging.handlers import RotatingFileHandler  # noqa: E402

SERVICE_NAME = "MigradorFacturasSAI"
DISPLAY_NAME = "Migrador Facturación Web - SAI (Firebird)"
DESCRIPTION = ("Sincroniza clientes, ítems y formas de pago de SAI (Firebird) con la facturación web "
               "y graba las facturas web en SAI (OE/OEDET/PAGOS). Formulario en http://127.0.0.1:8790")


def setup_logging(console: bool):
    handlers = [RotatingFileHandler(os.path.join(BASE_DIR, "migrador.log"), maxBytes=5 * 1024 * 1024,
                                    backupCount=5, encoding="utf-8")]
    if console:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", handlers=handlers, force=True)


def run(stop_event: threading.Event):
    """Arranca el motor y el formulario web hasta que se pida detener."""
    import auditoria
    import config
    from motor import Motor
    from web import WebServer

    log = logging.getLogger("migrador")
    auditoria.init()
    cfg = config.load()
    if not os.path.exists(config.CONFIG_PATH):
        config.save(cfg)  # crea config.json con los valores por defecto

    motor = Motor()
    try:
        web = WebServer(motor, int(cfg["web"]["puerto"]))
    except OSError as e:
        # El puerto ocupado indica casi siempre otra instancia del migrador: no se arrancan dos
        log.error(f"No se pudo abrir el puerto {cfg['web']['puerto']} ({e}). ¿Ya hay un migrador en ejecución?")
        auditoria.evento("servicio", "error", f"No se pudo abrir el puerto {cfg['web']['puerto']}: {e}")
        raise SystemExit(1)
    web.start()
    motor.start()
    stop_event.wait()
    motor.stop()
    web.stop()


# ── Servicio de Windows ───────────────────────────────────────────────────────
try:
    import servicemanager
    import win32event
    import win32service
    import win32serviceutil

    class MigradorService(win32serviceutil.ServiceFramework):
        _svc_name_ = SERVICE_NAME
        _svc_display_name_ = DISPLAY_NAME
        _svc_description_ = DESCRIPTION
        if FROZEN:  # el .exe se registra a sí mismo
            _exe_name_ = sys.executable
        else:
            # El SCM ejecuta: <python.exe base> "<este archivo>"
            _exe_name_ = getattr(sys, "_base_executable", sys.executable)
            # -s: ignora las librerías del perfil de usuario; solo las de .venv
            _exe_args_ = f'-s "{os.path.abspath(__file__)}"'

        def __init__(self, args):
            super().__init__(args)
            self.stop_event = threading.Event()
            self.h_wait = win32event.CreateEvent(None, 0, 0, None)

        def SvcStop(self):
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            self.stop_event.set()
            win32event.SetEvent(self.h_wait)

        def SvcDoRun(self):
            servicemanager.LogMsg(servicemanager.EVENTLOG_INFORMATION_TYPE, servicemanager.PYS_SERVICE_STARTED,
                                  (self._svc_name_, ""))
            setup_logging(console=False)
            try:
                run(self.stop_event)
            except BaseException:
                logging.getLogger("migrador").exception("El servicio terminó con error")
                raise

    HAS_PYWIN32 = True
except ImportError:
    HAS_PYWIN32 = False


def main():
    args = sys.argv[1:]
    if args and args[0] in ("consola", "una-vez", "simular"):
        setup_logging(console=True)
        if args[0] == "consola":
            stop = threading.Event()
            print("Migrador en consola. Formulario: http://127.0.0.1:<puerto> (ver config.json). Ctrl+C para salir.")
            try:
                run_thread = threading.Thread(target=run, args=(stop,), daemon=True)
                run_thread.start()
                while run_thread.is_alive():
                    run_thread.join(0.5)
            except KeyboardInterrupt:
                stop.set()
                run_thread.join(30)
            return
        import auditoria
        import config
        from motor import Motor

        auditoria.init()
        res = Motor().ejecutar_ciclo(config.load(), "manual", forzar=True, dry_run=args[0] == "simular")
        print(res)
        return

    if not HAS_PYWIN32:
        print("pywin32 no está instalado. Use instalar.bat o: python servicio.py consola")
        sys.exit(1)
    if not args:
        # Lo ejecuta el administrador de servicios de Windows
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(MigradorService)
        servicemanager.StartServiceCtrlDispatcher()
    else:
        win32serviceutil.HandleCommandLine(MigradorService)


if __name__ == "__main__":
    main()
