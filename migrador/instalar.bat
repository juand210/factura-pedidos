@echo off
setlocal EnableExtensions
:: ============================================================================
::  INSTALADOR DEL MIGRADOR SAI <-> FACTURACION WEB (servicio de Windows)
::  Doble clic: pide permisos de administrador, prepara Python y deja el
::  servicio instalado, iniciado y con arranque automatico.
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
set "PORT=8790"

echo ============================================================================
echo  Instalando servicio %SERVICE%
echo  Carpeta: %~dp0
echo ============================================================================
echo.

:: -- 1. Python 3.10+ de 64 bits ------------------------------------------------
set "PY="
for /f "delims=" %%i in ('where python 2^>nul') do if not defined PY call :checkpy "%%i"
if not defined PY if exist "%ProgramFiles%\Python312\python.exe" call :checkpy "%ProgramFiles%\Python312\python.exe"
if not defined PY if exist "%ProgramFiles%\Python313\python.exe" call :checkpy "%ProgramFiles%\Python313\python.exe"
if not defined PY (
    echo [1/5] No se encontro Python 3.10+ de 64 bits. Instalando Python 3.12 con winget...
    winget install -e --id Python.Python.3.12 --scope machine --silent --accept-package-agreements --accept-source-agreements
    if exist "%ProgramFiles%\Python312\python.exe" call :checkpy "%ProgramFiles%\Python312\python.exe"
)
if not defined PY (
    echo.
    echo ERROR: no hay Python 3.10+ de 64 bits. Instalelo desde https://www.python.org
    echo        ^(marcar "Install for all users" y "Add to PATH"^) y vuelva a ejecutar este archivo.
    pause
    exit /b 1
)
echo [1/5] Python: %PY%

:: -- 2. Si ya estaba instalado, se detiene para actualizar ---------------------
sc query %SERVICE% >nul 2>&1
if %errorlevel% equ 0 (
    echo [2/5] El servicio ya existe: se detiene para reinstalar...
    net stop %SERVICE% >nul 2>&1
    sc delete %SERVICE% >nul 2>&1
    timeout /t 3 /nobreak >nul
) else (
    echo [2/5] Instalacion nueva
)

:: -- 3. Entorno virtual y librerias --------------------------------------------
:: Un .venv copiado de otro equipo apunta a un Python que aqui no existe: se recrea
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import sys" >nul 2>&1 || rmdir /s /q ".venv"
)
if not exist ".venv\Scripts\python.exe" (
    echo [3/5] Creando entorno virtual...
    "%PY%" -m venv .venv || goto :error
) else (
    echo [3/5] Entorno virtual existente
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q --upgrade pip
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt || goto :error
".venv\Scripts\python.exe" -c "import fdb, win32serviceutil, win32crypt" || goto :error

:: -- 4. Registrar el servicio --------------------------------------------------
echo [4/5] Registrando el servicio de Windows...
".venv\Scripts\python.exe" servicio.py --startup auto install || goto :error
:: Arranque retrasado (espera al servicio de Firebird) y reinicio automatico si falla
sc config %SERVICE% start= delayed-auto >nul
sc failure %SERVICE% reset= 86400 actions= restart/60000/restart/60000/restart/300000 >nul

:: -- 5. Iniciar ----------------------------------------------------------------
echo [5/5] Iniciando...
net start %SERVICE% || goto :error

echo.
echo ============================================================================
echo  Servicio instalado e iniciado.
echo  Formulario de configuracion y auditoria: http://127.0.0.1:%PORT%
echo  Log tecnico: %~dp0migrador.log
echo ============================================================================
start "" "http://127.0.0.1:%PORT%"
pause
exit /b 0

:checkpy
"%~1" -c "import sys, struct; sys.exit(0 if sys.version_info >= (3, 10) and struct.calcsize('P') == 8 else 1)" >nul 2>&1 && set "PY=%~1"
exit /b 0

:error
echo.
echo ERROR: la instalacion no termino. Revise los mensajes de arriba.
pause
exit /b 1
