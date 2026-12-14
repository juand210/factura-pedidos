@echo off
setlocal EnableExtensions
:: ============================================================================
::  INSTALADOR DEL MIGRADOR SAI <-> FACTURACION WEB (servicio de Windows)
::  MigradorSAI.exe lleva Python y las librerias adentro: no hay que instalar
::  nada. Doble clic: pide permisos de Administrador y deja el servicio
::  instalado, iniciado y con arranque automatico.
::  Instalelo en una carpeta fija (p. ej. C:\MigradorSAI): el servicio corre
::  desde aqui. Volver a ejecutarlo con una version nueva = actualizar
::  (config.json y la auditoria migrador.db se conservan).
:: ============================================================================
title Instalar Migrador SAI

net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Solicitando permisos de Administrador...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

cd /d "%~dp0"
set "SERVICE=MigradorFacturasSAI"
set "EXE=%~dp0MigradorSAI.exe"
set "PORT=8790"
for /f "tokens=2 delims=:, " %%p in ('findstr /c:"puerto" config.json 2^>nul') do set "PORT=%%p"

echo ============================================================================
echo  Instalando servicio %SERVICE%
echo  Carpeta: %~dp0
echo ============================================================================
echo.
if not exist "%EXE%" (
    echo ERROR: no esta MigradorSAI.exe. Descomprima el paquete completo.
    goto :error
)
if not exist "%~dp0fbclient.dll" echo AVISO: falta fbclient.dll ^(cliente de Firebird^): indique su ruta en el formulario.

:: -- 1. Si ya estaba instalado (esta u otra version), se detiene ----------------
sc query %SERVICE% >nul 2>&1
if %errorlevel% equ 0 (
    echo [1/3] El servicio ya existe: se detiene para reinstalar...
    for /f "tokens=1,* delims=:" %%a in ('sc qc %SERVICE% ^| findstr /i "BINARY_PATH_NAME"') do echo        Instalacion anterior:%%b
    net stop %SERVICE% >nul 2>&1
    sc delete %SERVICE% >nul 2>&1
    ping -n 4 127.0.0.1 >nul
) else (
    echo [1/3] Instalacion nueva
)

:: -- 2. Registrar ----------------------------------------------------------------
echo [2/3] Registrando el servicio de Windows...
"%EXE%" --startup auto install || goto :error
:: Arranque retrasado (espera al servicio de Firebird) y reinicio automatico si falla
sc config %SERVICE% start= delayed-auto >nul
sc failure %SERVICE% reset= 86400 actions= restart/60000/restart/60000/restart/300000 >nul

:: -- 3. Iniciar --------------------------------------------------------------------
echo [3/3] Iniciando...
net start %SERVICE% || goto :error

echo.
echo ============================================================================
echo  Servicio instalado e iniciado: arranca solo al encender el equipo.
echo  Formulario de configuracion y auditoria: http://127.0.0.1:%PORT%
echo  Log tecnico: %~dp0migrador.log
echo ============================================================================
start "" "http://127.0.0.1:%PORT%"
pause
exit /b 0

:error
echo.
echo ERROR: la instalacion no termino. Revise los mensajes de arriba.
pause
exit /b 1
