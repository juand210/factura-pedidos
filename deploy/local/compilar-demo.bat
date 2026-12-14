@echo off
setlocal EnableExtensions
:: ============================================================================
::  COMPILAR EL INSTALADOR LOCAL DE DEMOSTRACION (equipo de desarrollo)
::
::  Deja build\FacturacionWebDemo\ y build\FacturacionWebDemo-AAAAMMDD.zip con:
::     instalar.bat / desinstalar.bat / LEEME.txt
::     FacturacionWeb.exe   lanzador (abre el navegador; inicia los servicios si estan detenidos)
::     app\                 FacturacionWebBackend.exe + _internal\ + web\
::     pgsql\               PostgreSQL portatil (bin, lib, share) de este equipo
::     opcional\            MigradorSAI-AAAAMMDD.zip (migrador de SAI)
::  Y aparte build\MigradorSAI-AAAAMMDD.zip: el servicio que sincroniza con SAI.
::  Requiere aqui: lo de deploy\windows\compilar.bat (Python 64 bits, Node.js) y
::  PostgreSQL instalado (se copian sus binarios). Otro PostgreSQL:  set PGHOME=C:\ruta
:: ============================================================================
title Compilar instalador local de Facturacion Web
for %%i in ("%~dp0..\..") do set "ROOT=%%~fi"
set "BUILD=%ROOT%\build"
set "OUT=%BUILD%\FacturacionWebDemo"

:: -- 1. Backend y pagina web (mismo paquete del servidor) ------------------------
echo [1/4] Compilando backend y pagina web (deploy\windows\compilar.bat)...
call "%ROOT%\deploy\windows\compilar.bat" || goto :error

:: -- 2. Lanzador ---------------------------------------------------------------------
echo [2/4] Compilando FacturacionWeb.exe...
"%BUILD%\venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --log-level WARN ^
    --distpath "%BUILD%\lanzador" --workpath "%BUILD%\work-lanzador" "%~dp0FacturacionWeb.spec" || goto :error

:: -- 3. PostgreSQL portatil --------------------------------------------------------
if not defined PGHOME (
    for /f "delims=" %%d in ('powershell -NoProfile -Command "Get-ChildItem \"$env:ProgramFiles\PostgreSQL\*\bin\initdb.exe\" -ErrorAction SilentlyContinue | Sort-Object { [int]($_.Directory.Parent.Name -replace '\D','') } -Descending | Select-Object -First 1 | ForEach-Object { $_.Directory.Parent.FullName }"') do set "PGHOME=%%d"
)
if not exist "%PGHOME%\bin\initdb.exe" (
    echo ERROR: no se encontro PostgreSQL. Instalelo o indique  set PGHOME=C:\Program Files\PostgreSQL\16
    goto :error
)
echo [3/4] PostgreSQL portatil desde %PGHOME%

:: -- 4. Paquete ---------------------------------------------------------------------
echo [4/4] Armando el paquete...
if exist "%OUT%" rmdir /s /q "%OUT%"
mkdir "%OUT%" || goto :error
robocopy "%BUILD%\FacturacionWeb" "%OUT%\app" /E /XD instalar /XF .env .env.example LEEME-INSTALACION.md /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 goto :error
for %%d in (bin lib share) do (
    robocopy "%PGHOME%\%%d" "%OUT%\pgsql\%%d" /E /XD pgAdmin* stackbuilder* /NFL /NDL /NJH /NJS /NP >nul
    if errorlevel 8 goto :error
)
if exist "%PGHOME%\server_license.txt" copy /y "%PGHOME%\server_license.txt" "%OUT%\pgsql\LICENCIA-PostgreSQL.txt" >nul
copy /y "%BUILD%\lanzador\FacturacionWeb.exe" "%OUT%\" >nul || goto :error
for %%f in (instalar.bat desinstalar.bat LEEME.txt) do copy /y "%~dp0%%f" "%OUT%\" >nul || goto :error
for /f %%d in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd"') do set "FECHA=%%d"
:: Migrador de SAI (servicio aparte, va en el equipo que tiene SAI): MigradorSAI.exe, sin Python
call "%ROOT%\migrador\compilar.bat" >"%BUILD%\compilar-migrador.log" 2>&1 || ( echo ERROR: revise %BUILD%\compilar-migrador.log & goto :error )
mkdir "%OUT%\opcional" 2>nul
copy /y "%BUILD%\MigradorSAI-%FECHA%.zip" "%OUT%\opcional\" >nul || goto :error
set "ZIP=%BUILD%\FacturacionWebDemo-%FECHA%.zip"
if exist "%ZIP%" del /q "%ZIP%"
powershell -NoProfile -Command "Compress-Archive -Path '%OUT%\*' -DestinationPath '%ZIP%'" || goto :error

echo.
echo ============================================================================
echo  Instalador local listo:
echo    %ZIP%
echo  Migrador de SAI (servicio aparte):
echo    %BUILD%\MigradorSAI-%FECHA%.zip
echo  En el equipo de la demostracion: descomprimir y doble clic en instalar.bat
echo ============================================================================
exit /b 0

:error
echo.
echo ERROR: la compilacion no termino.
exit /b 1
