@echo off
:: Ejecuta el migrador en esta ventana (pruebas). No usar mientras el servicio esta iniciado.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Primero ejecute instalar.bat para preparar el entorno.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" servicio.py consola
pause
