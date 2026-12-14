"""Backend de Facturación y Pedidos web como servicio de Windows.

  python servicio.py consola                     -> ejecuta en consola (Ctrl+C para salir)
  python servicio.py install|start|stop|remove   -> servicio de Windows
  python servicio.py cli create-superadmin soporte  -> comandos de app.cli

Compilado (deploy/windows/compilar.bat) queda como FacturacionWebBackend.exe con Python y todas las
librerías adentro: el servidor no necesita Python. Mismos comandos: FacturacionWebBackend.exe consola, etc.

Atiende /api, /admin y la página web (frontend/dist) de todas las empresas en 127.0.0.1:8000;
IIS publica ese puerto en internet con HTTPS (deploy/windows/3-configurar-iis.ps1).

El servicio se registra con el python.exe base y este script, y agrega las librerías del entorno
virtual .venv (mismo esquema que el migrador): funciona aunque Python esté instalado para un solo
usuario y no depende del lanzador del venv.
"""
import os
import site
import sys

FROZEN = getattr(sys, "frozen", False)  # ejecutable de PyInstaller
# Carpeta del .env, logs/ y web/: la del .exe compilado o la de este archivo
BASE_DIR = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
if not FROZEN:
    _VENV_SITE = os.path.join(BASE_DIR, ".venv", "Lib", "site-packages")
    if os.path.isdir(_VENV_SITE):
        site.addsitedir(_VENV_SITE)  # procesa pywin32.pth (DLLs de pywin32)
    if BASE_DIR not in sys.path:
        sys.path.insert(0, BASE_DIR)
# El .env se lee desde la carpeta actual: el servicio arranca en C:\Windows\System32
os.chdir(BASE_DIR)

import logging  # noqa: E402
import threading  # noqa: E402
from logging.handlers import RotatingFileHandler  # noqa: E402

SERVICE_NAME = "FacturacionWebBackend"
DISPLAY_NAME = "Facturación y Pedidos Web - Backend"
DESCRIPTION = ("API, administración y página web de Facturación y Pedidos (multiempresa). "
               "Escucha en 127.0.0.1:8000; IIS lo publica con HTTPS.")
LOG_DIR = os.path.join(BASE_DIR, "logs")


def _env(name: str, default: str) -> str:
    """Valor del .env (o del entorno) sin cargar toda la configuración de la app."""
    if os.environ.get(name):
        return os.environ[name]
    try:
        with open(os.path.join(BASE_DIR, ".env"), encoding="utf-8") as f:
            for line in f:
                key, _, value = line.partition("=")
                if key.strip() == name:
                    return value.split(" #", 1)[0].strip().strip('"').strip("'") or default
    except OSError:
        pass
    return default


def setup_logging(console: bool):
    os.makedirs(LOG_DIR, exist_ok=True)
    handlers = [RotatingFileHandler(os.path.join(LOG_DIR, "backend.log"), maxBytes=10 * 1024 * 1024,
                                    backupCount=10, encoding="utf-8")]
    if console:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                        handlers=handlers, force=True)


def build_server():
    import uvicorn

    from app.main import app

    config = uvicorn.Config(
        app,
        host=_env("BIND_HOST", "127.0.0.1"),       # solo local: internet entra por IIS (HTTPS)
        port=int(_env("BIND_PORT", "8000")),
        proxy_headers=True,                          # IP y esquema reales que envía IIS
        forwarded_allow_ips=_env("FORWARDED_ALLOW_IPS", "127.0.0.1"),
        log_config=None,                             # usa el logging de este archivo (logs/backend.log)
        access_log=True,
        timeout_keep_alive=30,
    )
    return uvicorn.Server(config)


def default_frontend():
    """Si el .env no dice dónde está la página web: web/ junto al .exe, o frontend/dist del proyecto."""
    if _env("FRONTEND_DIR", ""):
        return
    for dist in (os.path.join(BASE_DIR, "web"), os.path.normpath(os.path.join(BASE_DIR, "..", "frontend", "dist"))):
        if os.path.isfile(os.path.join(dist, "index.html")):
            os.environ["FRONTEND_DIR"] = dist
            return


def run(stop_event: threading.Event):
    log = logging.getLogger("backend")
    default_frontend()
    server = build_server()
    # uvicorn instala manejadores de señales que en un servicio no aplican
    server.install_signal_handlers = lambda: None

    def watch():
        stop_event.wait()
        server.should_exit = True

    threading.Thread(target=watch, name="stop-watch", daemon=True).start()
    log.info(f"Backend iniciado en {server.config.host}:{server.config.port} "
             f"(web: {os.environ.get('FRONTEND_DIR') or 'no configurada'})")
    server.run()
    log.info("Backend detenido")


# ── Servicio de Windows ───────────────────────────────────────────────────────
try:
    import servicemanager
    import win32event
    import win32service
    import win32serviceutil

    class BackendService(win32serviceutil.ServiceFramework):
        _svc_name_ = SERVICE_NAME
        _svc_display_name_ = DISPLAY_NAME
        _svc_description_ = DESCRIPTION
        if FROZEN:  # el .exe se registra a sí mismo
            _exe_name_ = sys.executable
        else:
            _exe_name_ = getattr(sys, "_base_executable", sys.executable)
            _exe_args_ = f'-s "{os.path.abspath(__file__)}"'

        def __init__(self, args):
            super().__init__(args)
            self.stop_event = threading.Event()

        def SvcStop(self):
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            self.stop_event.set()

        def SvcDoRun(self):
            servicemanager.LogMsg(servicemanager.EVENTLOG_INFORMATION_TYPE, servicemanager.PYS_SERVICE_STARTED,
                                  (self._svc_name_, ""))
            setup_logging(console=False)
            try:
                run(self.stop_event)
            except BaseException:
                logging.getLogger("backend").exception("El servicio terminó con error")
                raise

    HAS_PYWIN32 = True
except ImportError:
    HAS_PYWIN32 = False
    win32event = None


def main():
    args = sys.argv[1:]
    if args and args[0] == "cli":
        # Comandos de administración (create-superadmin, init-db...) sin Python instalado
        from app import cli
        os.environ["APP_CLI_PROG"] = f"{os.path.basename(sys.argv[0])} cli"
        sys.argv = [sys.argv[0]] + args[1:]
        cli.main()
        return
    if args and args[0] == "consola":
        setup_logging(console=True)
        stop = threading.Event()
        print(f"Backend en consola: http://127.0.0.1:{_env('BIND_PORT', '8000')}  (Ctrl+C para salir)")
        t = threading.Thread(target=run, args=(stop,), daemon=True)
        t.start()
        try:
            while t.is_alive():
                t.join(0.5)
        except KeyboardInterrupt:
            stop.set()
            t.join(30)
        return
    if not HAS_PYWIN32:
        print("pywin32 no está instalado. Use deploy/windows/2-instalar-backend.bat o: python servicio.py consola")
        sys.exit(1)
    if not args:
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(BackendService)
        servicemanager.StartServiceCtrlDispatcher()
    else:
        win32serviceutil.HandleCommandLine(BackendService)


if __name__ == "__main__":
    main()
