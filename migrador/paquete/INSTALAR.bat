@echo off
setlocal EnableExtensions
:: ============================================================================
::  INSTALADOR DEL MIGRADOR SAI <-> FACTURACION WEB
::  Un solo archivo para instalar por primera vez o para actualizar:
::    - Equipo nuevo:   copia el programa a C:\MigradorSAI y crea el servicio.
::    - Ya instalado:   reemplaza el programa donde este y conserva la
::                      configuracion, la auditoria y los logs.
::  No necesita Python ni nada mas. Sirve desde una USB.
::  INSTALAR.bat /ver  solo muestra lo que haria.
:: ============================================================================
title Instalar Migrador SAI
set "SERVICE=MigradorFacturasSAI"
set "SRC=%~dp0programa"
set "DST=C:\MigradorSAI"
set "MODO=nueva"
set "IMG="

if not exist "%SRC%\MigradorSAI.exe" (
    echo ERROR: falta la carpeta "programa". Extraiga TODO el .zip antes de ejecutar INSTALAR.bat
    goto :error
)

:: -- Esta instalado? ------------------------------------------------------------
for /f "tokens=2,*" %%a in ('reg query "HKLM\SYSTEM\CurrentControlSet\Services\%SERVICE%" /v ImagePath 2^>nul ^| findstr /i "ImagePath"') do set "IMG=%%b"
if not defined IMG goto :plan
set "IMG=%IMG:"=%"
for %%i in ("%IMG%") do set "EXENAME=%%~nxi" & set "INST=%%~dpi"
if /i "%EXENAME%"=="MigradorSAI.exe" (
    set "MODO=actualizar"
    set "DST=%INST:~0,-1%"
) else (
    set "MODO=otro"
)

:plan
echo ============================================================================
echo  MIGRADOR SAI
echo  Carpeta: %DST%
if "%MODO%"=="nueva"      echo  Instalacion nueva
if "%MODO%"=="actualizar" echo  Ya esta instalado: se actualiza y se conserva la configuracion
if "%MODO%"=="otro"       echo  Hay un migrador anterior: %IMG%
echo ============================================================================
if /i "%~1"=="/ver" exit /b 0

net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Solicitando permisos de Administrador...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

if not "%MODO%"=="otro" goto :detener
echo.
echo  ATENCION: ese migrador anterior puede ser de OTRA aplicacion web. Si continua
echo  deja de funcionar y se reemplaza por este. Sus archivos no se borran.
set "RESP="
set /p "RESP=Escriba SI para reemplazarlo: "
if /i not "%RESP%"=="SI" (
    echo Cancelado: no se cambio nada.
    goto :error
)

:detener
if "%MODO%"=="nueva" goto :copiar
echo [1/4] Deteniendo el servicio...
net stop %SERVICE% >nul 2>&1

:copiar
echo [2/4] Copiando el programa...
set "PROPIA="
if not exist "%DST%\" set "PROPIA=1"
:: Solo agrega y reemplaza: nunca toca config.json, migrador.db ni los logs
robocopy "%SRC%" "%DST%" /E /R:10 /W:3 /XF config.json migrador.db* *.log /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 (
    echo ERROR: no se pudieron copiar los archivos. Cierre las ventanas del migrador y repita.
    if "%MODO%"=="actualizar" net start %SERVICE%
    goto :error
)
if not exist "%DST%\config.json" copy /y "%SRC%\config.inicial.json" "%DST%\config.json" >nul
:: Carpeta nueva: solo los administradores cambian el programa que ejecuta el servicio
if defined PROPIA icacls "%DST%" /inheritance:r /grant:r "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-545:(OI)(CI)RX" >nul

echo [3/4] Registrando el servicio de Windows...
if "%MODO%"=="actualizar" goto :iniciar
if "%MODO%"=="otro" (
    sc delete %SERVICE% >nul 2>&1
    ping -n 4 127.0.0.1 >nul
)
"%DST%\MigradorSAI.exe" --startup auto install || goto :error

:iniciar
:: Arranque retrasado (espera a Firebird) y reinicio automatico si falla
sc config %SERVICE% start= delayed-auto >nul
sc failure %SERVICE% reset= 86400 actions= restart/60000/restart/60000/restart/300000 >nul
echo [4/4] Iniciando...
net start %SERVICE% || goto :error

set "PORT=8790"
for /f "tokens=2 delims=:, " %%p in ('findstr /c:"puerto" "%DST%\config.json" 2^>nul') do set "PORT=%%p"
powershell -NoProfile -Command "foreach ($i in 1..20) { try { $r = Invoke-WebRequest http://127.0.0.1:%PORT%/ -UseBasicParsing -TimeoutSec 3; exit 0 } catch { Start-Sleep 1 } }; exit 1"
if errorlevel 1 (
    echo AVISO: el formulario no respondio en http://127.0.0.1:%PORT%  Revise %DST%\migrador.log
    goto :error
)

echo.
echo ============================================================================
if "%MODO%"=="actualizar" (
    echo  MIGRADOR ACTUALIZADO. No hay que configurar nada.
) else (
    echo  MIGRADOR INSTALADO. Falta configurarlo en el formulario que se abre:
    echo    1. Ruta de la base .FDB de SAI, usuario y clave de Firebird
    echo    2. Clave del migrador de la empresa ^(se genera en /admin de la web^)
    echo    3. Probar conexion en los dos y Guardar
)
echo  Formulario: http://127.0.0.1:%PORT%
echo ============================================================================
start "" "http://127.0.0.1:%PORT%"
pause
exit /b 0

:error
echo.
echo La instalacion no termino.
pause
exit /b 1
