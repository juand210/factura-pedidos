@echo off
setlocal EnableExtensions
:: ============================================================================
::  DESINSTALADOR DEL MIGRADOR SAI (conserva config.json y la auditoria)
:: ============================================================================
title Desinstalar Migrador SAI

net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Solicitando permisos de Administrador...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

cd /d "%~dp0"
set "SERVICE=MigradorFacturasSAI"

sc query %SERVICE% >nul 2>&1
if %errorlevel% neq 0 (
    echo El servicio %SERVICE% no esta instalado.
    pause
    exit /b 0
)

echo Deteniendo %SERVICE%...
net stop %SERVICE% >nul 2>&1
sc delete %SERVICE%

echo.
echo Servicio removido. La configuracion (config.json) y la auditoria (migrador.db)
echo se conservan en %~dp0 por si se vuelve a instalar.
pause
