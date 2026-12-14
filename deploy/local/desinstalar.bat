@echo off
setlocal EnableExtensions
:: ============================================================================
::  DESINSTALAR FACTURACION WEB (instalacion local)
::  Detiene la aplicacion y BORRA la carpeta con la base de datos y los accesos
::  directos. No toca nada fuera de esa carpeta.
::  Otra carpeta:  desinstalar.bat "D:\FacturacionWeb"
:: ============================================================================
title Desinstalar Facturacion Web (local)
set "INST=%LOCALAPPDATA%\FacturacionWebDemo"
if not "%~1"=="" set "INST=%~f1"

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
echo  Se borrara %INST%
echo  INCLUYE LA BASE DE DATOS: pedidos, facturas, usuarios y configuracion.
echo ============================================================================
set "OK="
set /p "OK=Escriba SI para continuar: "
if /i not "%OK%"=="SI" (
    echo Cancelado. No se borro nada.
    pause
    exit /b 0
)
"%INST%\FacturacionWeb.exe" --detener --silencioso
ping -n 4 127.0.0.1 >nul
powershell -NoProfile -Command ^
  "Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Facturacion Web.lnk');" ^
  "Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path ([Environment]::GetFolderPath('Programs')) 'Facturacion Web')"
rmdir /s /q "%INST%"
if exist "%INST%" (
    echo AVISO: no se pudo borrar todo %INST% ^(algun archivo en uso^). Cierre la aplicacion y borrela a mano.
) else (
    echo Facturacion Web desinstalada.
)
pause
exit /b 0
