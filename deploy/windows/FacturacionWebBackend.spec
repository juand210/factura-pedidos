# -*- mode: python ; coding: utf-8 -*-
# PyInstaller: backend (FastAPI + uvicorn + psycopg + pywin32) en FacturacionWebBackend.exe.
# Se usa desde compilar.bat; las rutas son relativas a esta carpeta (deploy/windows).
import os

from PyInstaller.utils.hooks import collect_all, collect_submodules

BACKEND = os.path.abspath(os.path.join(SPECPATH, "..", "..", "backend"))

datas = [(os.path.join(BACKEND, "app", "static"), os.path.join("app", "static"))]
binaries = []
hiddenimports = (
    collect_submodules("app")                # routers, servicios, modelos
    + collect_submodules("uvicorn")          # loops/protocolos que uvicorn carga por nombre
    + collect_submodules("sqlalchemy.dialects.postgresql")
    + ["win32timezone", "multipart", "python_multipart", "dotenv", "psycopg_binary.pq", "psycopg_binary._psycopg"]
)
for pkg in ("psycopg", "psycopg_binary", "bcrypt", "jwt"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    [os.path.join(BACKEND, "servicio.py")],
    pathex=[BACKEND],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "IPython", "matplotlib", "numpy"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="FacturacionWebBackend",
    console=True,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name="FacturacionWeb")
