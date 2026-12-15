@echo off
setlocal EnableExtensions
:: ============================================================================
::  PREPARAR LA BASE DE NEON PARA VERCEL (una vez, en el equipo de desarrollo)
::  Pide la cadena de conexion y crea tablas, empresa, administrador y
::  superadministrador. Requiere Python 3.10+.
:: ============================================================================
title Preparar base de datos para Vercel
chcp 65001 >nul
set "PYTHONUTF8=1"
for %%i in ("%~dp0..\..") do set "ROOT=%%~fi"
set "VENV=%ROOT%\build\venv"
if not exist "%VENV%\Scripts\python.exe" (
    echo Preparando librerias, solo la primera vez...
    python -m venv "%VENV%" || goto :error
)
"%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r "%ROOT%\backend\requirements.txt" || goto :error
"%VENV%\Scripts\python.exe" "%~dp0preparar_base.py" || goto :error
echo.
pause
exit /b 0

:error
echo.
echo No se termino. Revise el mensaje de arriba.
pause
exit /b 1
