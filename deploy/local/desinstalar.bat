@echo off
setlocal EnableExtensions
:: ============================================================================
::  DESINSTALAR FACTURACION WEB (instalacion local)
::  Detiene y borra los servicios FacturacionWebBackend y FacturacionWebDB, los
::  accesos directos y la carpeta, INCLUIDA la base de datos.
::  Otra carpeta:  desinstalar.bat "D:\FacturacionWebDemo"
:: ============================================================================
title Desinstalar Facturacion Web (local)
set "INST=C:\FacturacionWebDemo"
if not "%~1"=="" set "INST=%~f1"

net session >nul 2>&1
if errorlevel 1 (
    echo Solicitando permisos de Administrador...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '\"%INST%\"' -Verb RunAs"
    exit /b
)
:: Si se ejecuta desde la carpeta que se va a borrar, se copia a TEMP y sigue desde alla
if /i "%~dp0"=="%INST%\" (
    copy /y "%~f0" "%TEMP%\desinstalar-facturacionweb.bat" >nul
    start "" cmd /c ""%TEMP%\desinstalar-facturacionweb.bat" "%INST%""
    exit /b 0
)

if not exist "%INST%\FacturacionWeb.exe" (
    echo No hay una instalacion en %INST%
    pause
    exit /b 1
)
echo ============================================================================
echo  Se borraran los servicios de Facturacion Web y la carpeta %INST%
echo  INCLUYE LA BASE DE DATOS: pedidos, facturas, usuarios y configuracion.
echo ============================================================================
set "OK="
set /p "OK=Escriba SI para continuar: "
if /i not "%OK%"=="SI" (
    echo Cancelado. No se borro nada.
    pause
    exit /b 0
)
:: Solo los servicios de esta carpeta
for %%s in (FacturacionWebBackend FacturacionWebDB) do (
    sc qc %%s 2>nul | findstr /i /c:"%INST%\\" >nul && (
        echo Quitando el servicio %%s...
        net stop %%s >nul 2>&1
        sc delete %%s >nul
    )
)
:: Instalacion sin servicios (version anterior): detener los procesos
"%INST%\FacturacionWeb.exe" --detener --silencioso >nul 2>&1
ping -n 4 127.0.0.1 >nul
powershell -NoProfile -Command ^
  "foreach ($d in 'CommonDesktopDirectory', 'Desktop') { Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path ([Environment]::GetFolderPath($d)) 'Facturacion Web.lnk') };" ^
  "foreach ($d in 'CommonPrograms', 'Programs') { Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path ([Environment]::GetFolderPath($d)) 'Facturacion Web') }"
rmdir /s /q "%INST%"
if exist "%INST%" (
    echo AVISO: no se pudo borrar todo %INST% ^(algun archivo en uso^). Reinicie el equipo y borrela a mano.
) else (
    echo Facturacion Web desinstalada.
)
pause
exit /b 0
