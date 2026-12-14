# -*- mode: python ; coding: utf-8 -*-
# PyInstaller: lanzador de la instalación local (FacturacionWeb.exe, un solo archivo, sin consola).
# Se usa desde compilar-demo.bat.
import os

a = Analysis(
    [os.path.join(SPECPATH, "lanzador.py")],
    excludes=["tkinter", "pytest", "IPython", "matplotlib", "numpy", "sqlalchemy", "fastapi"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="FacturacionWeb",
    console=False,
    upx=False,
)
