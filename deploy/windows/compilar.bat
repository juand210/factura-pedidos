@echo off
setlocal EnableExtensions
:: ============================================================================
::  COMPILAR EL PAQUETE DE INSTALACION (se ejecuta en el equipo de desarrollo)
::
::  Deja build\FacturacionWeb\ y build\FacturacionWeb-AAAAMMDD.zip con:
::     FacturacionWebBackend.exe + _internal\   backend con Python y librerias adentro
::     web\                                     pagina web compilada
::     instalar\                                scripts de la VM (pasos 1 a 4)
::  En la VM solo hace falta PostgreSQL: no se instala Python ni Node.js.
::  Requiere aqui: Python 3.10+ de 64 bits y Node.js (npm).
:: ============================================================================
title Compilar Facturacion Web
for %%i in ("%~dp0..\..") do set "ROOT=%%~fi"
set "BACKEND=%ROOT%\backend"
set "FRONTEND=%ROOT%\frontend"
set "BUILD=%ROOT%\build"
set "OUT=%BUILD%\FacturacionWeb"

:: -- 1. Python de 64 bits --------------------------------------------------------
set "PY="
for /f "delims=" %%i in ('where python 2^>nul') do if not defined PY call :checkpy "%%i"
if not defined PY (
    echo ERROR: se necesita Python 3.10+ de 64 bits para compilar.
    goto :error
)
echo [1/5] Python: %PY%

:: -- 2. Pagina web -----------------------------------------------------------------
echo [2/5] Compilando la pagina web...
pushd "%FRONTEND%" || goto :error
if not exist node_modules\.bin\vite.cmd ( call npm ci || goto :error )
call npm run build || goto :error
popd

:: -- 3. Entorno de compilacion -----------------------------------------------------
echo [3/5] Preparando librerias...
set "VENV=%BUILD%\venv"
if exist "%VENV%\Scripts\python.exe" (
    "%VENV%\Scripts\python.exe" -c "import sys" >nul 2>&1 || rmdir /s /q "%VENV%"
)
if not exist "%VENV%\Scripts\python.exe" ( "%PY%" -m venv "%VENV%" || goto :error )
"%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -q --upgrade pip
"%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r "%BACKEND%\requirements.txt" "pyinstaller>=6.0" || goto :error

:: -- 4. Ejecutable ------------------------------------------------------------------
echo [4/5] Compilando FacturacionWebBackend.exe...
if exist "%OUT%" rmdir /s /q "%OUT%"
"%VENV%\Scripts\python.exe" -m PyInstaller --noconfirm --clean --log-level WARN ^
    --distpath "%BUILD%" --workpath "%BUILD%\work" "%~dp0FacturacionWebBackend.spec" || goto :error

:: -- 5. Paquete ---------------------------------------------------------------------
echo [5/5] Armando el paquete...
robocopy "%FRONTEND%\dist" "%OUT%\web" /E /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 goto :error
mkdir "%OUT%\instalar" 2>nul
for %%f in (1-crear-base.ps1 2-instalar-servicio.bat 3-configurar-iis.ps1 4-programar-respaldo.ps1 respaldo-postgres.ps1) do (
    copy /y "%~dp0%%f" "%OUT%\instalar\" >nul || goto :error
)
copy /y "%BACKEND%\.env.example" "%OUT%\.env.example" >nul
copy /y "%ROOT%\DEPLOY_AZURE.md" "%OUT%\LEEME-INSTALACION.md" >nul
for /f %%d in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd"') do set "FECHA=%%d"
set "ZIP=%BUILD%\FacturacionWeb-%FECHA%.zip"
if exist "%ZIP%" del /q "%ZIP%"
powershell -NoProfile -Command "Compress-Archive -Path '%OUT%' -DestinationPath '%ZIP%'" || goto :error

echo.
echo ============================================================================
echo  Paquete listo:
echo    %OUT%
echo    %ZIP%
echo  Copie el zip a la VM, descomprimalo en C:\ (queda C:\FacturacionWeb) y siga
echo  instalar\: 1-crear-base.ps1, 2-instalar-servicio.bat, 3-configurar-iis.ps1,
echo  4-programar-respaldo.ps1
echo ============================================================================
exit /b 0

:checkpy
"%~1" -c "import sys, struct; sys.exit(0 if sys.version_info >= (3, 10) and struct.calcsize('P') == 8 else 1)" >nul 2>&1 && set "PY=%~1"
exit /b 0

:error
echo.
echo ERROR: la compilacion no termino. Revise los mensajes de arriba.
exit /b 1
