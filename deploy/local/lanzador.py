"""FacturacionWeb.exe: lanzador de la instalación local (demostración).

Modo servicio (lanzador.cfg: modo=servicio, lo deja instalar.bat): la base (FacturacionWebDB) y el
servidor (FacturacionWebBackend) son servicios de Windows que arrancan solos con el equipo; el
lanzador solo abre el navegador y, si están detenidos, los inicia (pide permisos de Administrador).

Modo portátil (sin servicios): inicia PostgreSQL (pgsql\\, datos en data\\) y el backend
(app\\FacturacionWebBackend.exe consola) sin ventanas, espera a que responda y abre el navegador.

    FacturacionWeb.exe            iniciar y abrir
    FacturacionWeb.exe --detener  detener el backend y PostgreSQL (--silencioso: sin mensaje)

La configuración la deja instalar.bat en lanzador.cfg (modo, puerto web, puerto de la base y empresa).
"""
import ctypes
import os
import subprocess
import sys
import time
import urllib.request
import webbrowser

TITLE = "Facturación Web"
NO_WINDOW = 0x08000000          # CREATE_NO_WINDOW
DETACHED = 0x00000008           # DETACHED_PROCESS
NEW_GROUP = 0x00000200          # CREATE_NEW_PROCESS_GROUP

BASE = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
PG_BIN = os.path.join(BASE, "pgsql", "bin")
DATA = os.path.join(BASE, "data")
APP = os.path.join(BASE, "app")
LOGS = os.path.join(BASE, "logs")
BACKEND = os.path.join(APP, "FacturacionWebBackend.exe")
PIDFILE = os.path.join(LOGS, "backend.pid")
SVC_DB, SVC_WEB = "FacturacionWebDB", "FacturacionWebBackend"


def message(text: str, error: bool = False) -> None:
    ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x10 if error else 0x40)


def config() -> dict:
    cfg = {"web_port": "8000", "db_port": "5544", "empresa": "demo"}
    try:
        with open(os.path.join(BASE, "lanzador.cfg"), encoding="utf-8") as f:
            for line in f:
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    cfg[k.strip()] = v.strip()
    except OSError:
        pass
    return cfg


def run(args: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, creationflags=NO_WINDOW, **kw)


def pg_running() -> bool:
    return run([os.path.join(PG_BIN, "pg_ctl.exe"), "status", "-D", DATA]).returncode == 0


def web_up(port: str) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as r:
            return r.status == 200
    except OSError:
        return False


def elevated(command: str) -> None:
    """Ejecuta un comando de cmd como Administrador (Windows pide confirmación), sin ventana."""
    ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", f"/c {command}", None, 0)


def wait_web(port: str, up: bool, seconds: int) -> bool:
    for _ in range(seconds):
        if web_up(port) == up:
            return True
        time.sleep(1)
    return web_up(port) == up


def open_browser(cfg: dict) -> None:
    empresa = cfg.get("empresa", "").strip()
    port = cfg["web_port"]
    webbrowser.open(f"http://127.0.0.1:{port}/{empresa}" if empresa else f"http://127.0.0.1:{port}/")


def start_services(cfg: dict) -> None:
    port = cfg["web_port"]
    if not web_up(port):
        # Arrancan solos con el equipo; si están detenidos se inician (sin permisos sc falla y se pide)
        for svc in (SVC_DB, SVC_WEB):
            run(["sc", "start", svc])
        if not wait_web(port, True, 15):
            elevated(f"net start {SVC_DB} & net start {SVC_WEB}")
            if not wait_web(port, True, 90):
                message(f"El servicio de Facturación Web no responde en el puerto {port}.\n\n"
                        f"Reinicie el equipo o revise {APP}\\logs\\backend.log", error=True)
                sys.exit(1)
    open_browser(cfg)


def stop_services(cfg: dict, quiet: bool) -> None:
    elevated(f"net stop {SVC_WEB} & net stop {SVC_DB}")
    if not quiet:
        if wait_web(cfg["web_port"], False, 30):
            message("Facturación Web detenida. Vuelve a iniciarse sola al encender el equipo "
                    "o con el acceso directo \"Facturacion Web\".")
        else:
            message("No se detuvo (¿canceló el permiso de Administrador?).", error=True)


def start(cfg: dict) -> None:
    os.makedirs(LOGS, exist_ok=True)
    if not os.path.isdir(DATA):
        message("La aplicación no está instalada en esta carpeta: ejecute instalar.bat", error=True)
        sys.exit(1)

    # 1. PostgreSQL portátil (solo escucha en localhost)
    if not pg_running():
        # Sin capturar la salida: el servidor de PostgreSQL hereda esos manejadores y no los cierra
        # (capturarla dejaría el lanzador esperando para siempre). El detalle queda en postgres.log.
        pglog = os.path.join(LOGS, "postgres.log")
        subprocess.run([os.path.join(PG_BIN, "pg_ctl.exe"), "start", "-w", "-t", "60", "-D", DATA, "-l", pglog],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=NO_WINDOW)
        if not pg_running():
            try:
                with open(pglog, encoding="utf-8", errors="replace") as f:
                    detalle = f.read()[-800:]
            except OSError:
                detalle = ""
            message(f"No se pudo iniciar la base de datos.\n\n{detalle}\n\nRevise {pglog}", error=True)
            sys.exit(1)

    # 2. Backend (sirve /api, /admin y la página web)
    port = cfg["web_port"]
    if not web_up(port):
        log = open(os.path.join(LOGS, "backend-consola.log"), "a", encoding="utf-8")
        proc = subprocess.Popen([BACKEND, "consola"], cwd=APP, stdout=log, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, creationflags=NO_WINDOW | DETACHED | NEW_GROUP)
        with open(PIDFILE, "w") as f:
            f.write(str(proc.pid))
        for _ in range(90):
            if web_up(port):
                break
            time.sleep(1)
        else:
            message(f"El servidor no respondió en el puerto {port}.\n\nRevise {LOGS}\\backend-consola.log "
                    f"y {APP}\\logs\\backend.log", error=True)
            sys.exit(1)

    open_browser(cfg)


def stop(quiet: bool = False) -> None:
    # Solo el backend que inició este lanzador (no otros FacturacionWebBackend.exe del equipo)
    try:
        with open(PIDFILE) as f:
            pid = int(f.read().strip())
        # El PID puede haberse reutilizado (p. ej. tras reiniciar el equipo): se confirma el programa
        info = run(["tasklist", "/fi", f"PID eq {pid}", "/fo", "csv", "/nh"]).stdout
        if "facturacionwebbackend.exe" in info.lower():
            run(["taskkill", "/f", "/t", "/pid", str(pid)])
        os.remove(PIDFILE)
    except (OSError, ValueError):
        pass
    if pg_running():
        run([os.path.join(PG_BIN, "pg_ctl.exe"), "stop", "-m", "fast", "-D", DATA])
    if not quiet:
        message("Facturación Web detenida.")


if __name__ == "__main__":
    cfg = config()
    servicio = cfg.get("modo") == "servicio"
    quiet = "--silencioso" in sys.argv[1:]
    if "--detener" in sys.argv[1:]:
        stop_services(cfg, quiet) if servicio else stop(quiet)
    else:
        start_services(cfg) if servicio else start(cfg)
