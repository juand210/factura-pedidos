@echo off
setlocal EnableExtensions
:: ============================================================================
::  COMPILAR EL MIGRADOR (equipo de desarrollo)
::  Deja build\MigradorSAI\ y build\MigradorSAI-AAAAMMDD.zip con:
::     MigradorSAI.exe + _internal\   Python, fdb y pywin32 adentro
::     ui\  fbclient.dll               formulario y cliente de Firebird
::     instalar.bat / desinstalar.bat / consola.bat / README.md
::  En el equipo con SAI no hay que instalar Python.
::  Requiere aqui: Python 3.10+ de 64 bits.
:: ============================================================================
title Compilar Migrador SAI
set "MIG=%~dp0"
set "MIG=%MIG:~0,-1%"
for %%i in ("%MIG%\..") do set "ROOT=%%~fi"
set "BUILD=%ROOT%\build"
set "OUT=%BUILD%\MigradorSAI"
set "VENV=%BUILD%\venv-migrador"

set "PY="
for /f "delims=" %%i in ('where python 2^>nul') do if not defined PY call :checkpy "%%i"
if not defined PY (
    echo ERROR: se necesita Python 3.10+ de 64 bits para compilar.
    goto :error
)
echo [1/3] Preparando librerias ^(%PY%^)...
if exist "%VENV%\Scripts\python.exe" (
    "%VENV%\Scripts\python.exe" -c "import sys" >nul 2>&1 || rmdir /s /q "%VENV%"
)
if not exist "%VENV%\Scripts\python.exe" ( "%PY%" -m venv "%VENV%" || goto :error )
"%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -q --upgrade pip
"%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r "%MIG%\requirements.txt" "pyinstaller>=6.0" || goto :error

echo [2/3] Compilando MigradorSAI.exe...
if exist "%OUT%" rmdir /s /q "%OUT%"
"%VENV%\Scripts\python.exe" -m PyInstaller --noconfirm --clean --log-level WARN ^
    --distpath "%BUILD%" --workpath "%BUILD%\work-migrador" "%MIG%\MigradorSAI.spec" || goto :error

echo [3/3] Armando el paquete...
robocopy "%MIG%\ui" "%OUT%\ui" /E /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 goto :error
copy /y "%MIG%\fbclient.dll" "%OUT%\" >nul || goto :error
copy /y "%MIG%\README.md" "%OUT%\" >nul
for %%f in (instalar.bat desinstalar.bat consola.bat) do copy /y "%MIG%\paquete\%%f" "%OUT%\" >nul || goto :error
for /f %%d in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd"') do set "FECHA=%%d"
set "ZIP=%BUILD%\MigradorSAI-%FECHA%.zip"
if exist "%ZIP%" del /q "%ZIP%"
powershell -NoProfile -Command "Compress-Archive -Path '%OUT%' -DestinationPath '%ZIP%'" || goto :error

echo.
echo ============================================================================
echo  Migrador listo: %ZIP%
echo  En el equipo con SAI: descomprimir en C:\ ^(queda C:\MigradorSAI^) y
echo  doble clic en instalar.bat
echo ============================================================================
exit /b 0

:checkpy
"%~1" -c "import sys, struct; sys.exit(0 if sys.version_info >= (3, 10) and struct.calcsize('P') == 8 else 1)" >nul 2>&1 && set "PY=%~1"
exit /b 0

:error
echo.
echo ERROR: la compilacion no termino.
exit /b 1
