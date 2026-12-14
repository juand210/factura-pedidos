"""Genera migrador-instalar.zip con solo lo necesario para instalar en otro equipo.

    python empaquetar.py

No incluye config.json (claves cifradas para este equipo), la auditoría, los logs ni .venv.
"""
import os
import zipfile

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DESTINO = os.path.join(BASE_DIR, "migrador-instalar.zip")

ARCHIVOS = [
    "instalar.bat", "desinstalar.bat", "consola.bat", "requirements.txt", "fbclient.dll", "README.md",
    "servicio.py", "motor.py", "catalogos.py", "facturas.py", "pedidos.py", "vendedores.py", "inventario.py", "firebird.py",
    "api_nube.py", "auditoria.py", "config.py", "web.py", "ui/index.html",
]


def main():
    faltan = [f for f in ARCHIVOS if not os.path.exists(os.path.join(BASE_DIR, f))]
    if faltan:
        raise SystemExit(f"Faltan archivos: {', '.join(faltan)}")
    with zipfile.ZipFile(DESTINO, "w", zipfile.ZIP_DEFLATED) as z:
        for f in ARCHIVOS:
            z.write(os.path.join(BASE_DIR, f), arcname=f"migrador/{f}")
    print(f"{DESTINO} ({os.path.getsize(DESTINO) / 1024:.0f} KB, {len(ARCHIVOS)} archivos)")


if __name__ == "__main__":
    main()
