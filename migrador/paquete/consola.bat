@echo off
:: Ejecuta el migrador en esta ventana (sin servicio), para pruebas. Ctrl+C para salir.
:: No lo use con el servicio iniciado: los dos usarian el mismo puerto y la misma base.
cd /d "%~dp0"
"%~dp0MigradorSAI.exe" consola
pause
