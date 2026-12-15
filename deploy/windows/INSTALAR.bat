@echo off
:: ============================================================================
::  INSTALADOR COMPLETO PARA LA VM WINDOWS DE AZURE
::  Doble clic. Pide el dominio y las claves, y ejecuta los pasos 1 a 4:
::  PostgreSQL, base de datos, servicio, IIS y respaldo diario.
::  Se puede repetir: lo que ya esta hecho se conserva.
:: ============================================================================
title Instalar Facturacion Web en el servidor
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Solicitando permisos de Administrador...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar-todo.ps1"
pause
