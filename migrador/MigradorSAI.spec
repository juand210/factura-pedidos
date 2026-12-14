# -*- mode: python ; coding: utf-8 -*-
# PyInstaller: migrador SAI <-> Facturación web en MigradorSAI.exe (Python, fdb y pywin32 adentro).
# Se usa desde compilar.bat. ui\ y fbclient.dll van junto al .exe (no dentro de _internal).
import os

from PyInstaller.utils.hooks import collect_submodules

HERE = SPECPATH
MODULOS = ["motor", "catalogos", "facturas", "pedidos", "vendedores", "inventario", "firebird",
           "api_nube", "auditoria", "config", "web"]

a = Analysis(
    [os.path.join(HERE, "servicio.py")],
    pathex=[HERE],
    hiddenimports=MODULOS + collect_submodules("fdb") + ["win32timezone", "win32crypt"],
    excludes=["tkinter", "pytest", "IPython", "matplotlib", "numpy"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MigradorSAI",
    console=True,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name="MigradorSAI")
