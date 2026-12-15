@echo off
setlocal EnableExtensions
:: ============================================================================
::  PASO 2 - BACKEND DE FACTURACION Y PEDIDOS WEB COMO SERVICIO DE WINDOWS
::  Registra FacturacionWebBackend.exe (Python y librerias ya van adentro:
::  no hay que instalar nada). Sirve /api, /admin y la pagina web en
::  127.0.0.1:8000; IIS lo publica en internet (paso 3).
::  Volver a ejecutarlo despues de copiar una version nueva = actualizar.
:: ============================================================================
title Instalar servicio Facturacion Web

net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Solicitando permisos de Administrador...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

:: /auto (INSTALAR.bat): sin pausas
set "AUTO=%~1"
set "SERVICE=FacturacionWebBackend"
for %%i in ("%~dp0..") do set "APP=%%~fi"
set "EXE=%APP%\FacturacionWebBackend.exe"
cd /d "%APP%" || goto :error
for /f "tokens=2 delims==" %%p in ('findstr /b /c:"BIND_PORT=" ".env" 2^>nul') do set "PORT=%%p"
if not defined PORT set "PORT=8000"
set "PORT=%PORT: =%"

echo ============================================================================
echo  Instalando servicio %SERVICE%
echo  Carpeta: %APP%
echo ============================================================================
echo.

if not exist "%EXE%" (
    echo ERROR: no esta %EXE%. Descomprima el paquete completo.
    goto :error
)
if not exist "%APP%\.env" (
    echo ERROR: falta %APP%\.env. Ejecute primero instalar\1-crear-base.ps1
    goto :error
)
if not exist "%APP%\web\index.html" echo AVISO: falta la carpeta web\ ^(la pagina no se vera, /api si^).

:: -- 1. Si ya estaba instalado, se detiene para actualizar ---------------------
sc query %SERVICE% >nul 2>&1
if %errorlevel% equ 0 (
    echo [1/4] El servicio ya existe: se detiene para actualizar...
    net stop %SERVICE% >nul 2>&1
    sc delete %SERVICE% >nul 2>&1
    timeout /t 3 /nobreak >nul
) else (
    echo [1/4] Instalacion nueva
)

:: -- 2. Registrar ----------------------------------------------------------------
echo [2/4] Registrando el servicio de Windows...
"%EXE%" --startup auto install || goto :error
sc config %SERVICE% start= delayed-auto >nul
for /f "tokens=2 delims=: " %%s in ('sc query state^= all ^| findstr /r /c:"SERVICE_NAME: postgresql-x64-[0-9]*"') do set "PGSVC=%%s"
if defined PGSVC (
    sc config %SERVICE% depend= %PGSVC% >nul
    echo        Depende de %PGSVC%
)
sc failure %SERVICE% reset= 86400 actions= restart/30000/restart/60000/restart/300000 >nul

:: -- 3. Iniciar --------------------------------------------------------------------
echo [3/4] Iniciando...
net start %SERVICE% || goto :error

:: -- 4. Comprobar --------------------------------------------------------------------
echo [4/4] Comprobando http://127.0.0.1:%PORT%/api/health ...
timeout /t 5 /nobreak >nul
powershell -NoProfile -Command "try { $r = Invoke-RestMethod http://127.0.0.1:%PORT%/api/health -TimeoutSec 20; Write-Host '       Responde:' ($r | ConvertTo-Json -Compress) } catch { Write-Host '       AVISO: no respondio aun. Revise logs\backend.log' }"

echo.
echo ============================================================================
echo  Servicio instalado e iniciado: http://127.0.0.1:%PORT%
echo  Log: %APP%\logs\backend.log
echo  Superadministrador (una vez):  FacturacionWebBackend.exe cli create-superadmin soporte
echo  Siguiente paso: instalar\3-configurar-iis.ps1
echo ============================================================================
if /i not "%AUTO%"=="/auto" pause
exit /b 0

:error
echo.
echo ERROR: la instalacion no termino. Revise los mensajes de arriba.
if /i not "%AUTO%"=="/auto" pause
exit /b 1
