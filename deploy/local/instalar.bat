@echo off
setlocal EnableExtensions EnableDelayedExpansion
:: ============================================================================
::  INSTALAR FACTURACION WEB EN ESTE EQUIPO (version local de demostracion)
::
::  Todo queda en una carpeta del usuario (no pide permisos de Administrador ni
::  instala servicios de Windows):
::     %LOCALAPPDATA%\FacturacionWebDemo
::        FacturacionWeb.exe   <- abre la aplicacion (acceso directo en el Escritorio)
::        app\                 backend + pagina web (FacturacionWebBackend.exe)
::        pgsql\               PostgreSQL portatil (solo escucha en este equipo)
::        data\                base de datos
::  No hace falta instalar Python, Node.js ni PostgreSQL.
::
::  Volver a ejecutarlo con una version nueva = actualizar (los datos se conservan).
::  Otra carpeta:  instalar.bat "D:\FacturacionWeb"
:: ============================================================================
title Instalar Facturacion Web (local)
set "SRC=%~dp0"
set "SRC=%SRC:~0,-1%"
set "INST=%LOCALAPPDATA%\FacturacionWebDemo"
if not "%~1"=="" set "INST=%~f1"
set "PG=%INST%\pgsql\bin"
set "BACKEND=%INST%\app\FacturacionWebBackend.exe"
set "LOGS=%INST%\logs"

echo ============================================================================
echo  Facturacion Web - instalacion local
echo  Carpeta: %INST%
echo ============================================================================
echo.

for %%f in ("app\FacturacionWebBackend.exe" "app\web\index.html" "pgsql\bin\pg_ctl.exe" "FacturacionWeb.exe") do (
    if not exist "%SRC%\%%~f" (
        echo ERROR: falta %%~f en el paquete. Descomprima el zip completo y ejecute instalar.bat desde ahi.
        goto :error
    )
)
if /i "%SRC%"=="%INST%" (
    echo ERROR: ejecute instalar.bat desde la carpeta del paquete descomprimido, no desde %INST%.
    goto :error
)

set "UPDATE="
if exist "%INST%\data\PG_VERSION" set "UPDATE=1"

:: -- 1. Detener lo que este corriendo (actualizacion) ---------------------------
if defined UPDATE (
    echo [1/7] Ya estaba instalada: se detiene para actualizar ^(los datos se conservan^)...
    if exist "%INST%\FacturacionWeb.exe" "%INST%\FacturacionWeb.exe" --detener --silencioso
    ping -n 3 127.0.0.1 >nul
) else (
    echo [1/7] Instalacion nueva
)

:: -- 2. Copiar programas ----------------------------------------------------------
echo [2/7] Copiando archivos...
mkdir "%INST%" 2>nul
mkdir "%LOGS%" 2>nul
:: app\ y pgsql\ se reemplazan completos, salvo la configuracion y los logs de app\
robocopy "%SRC%\app" "%INST%\app" /MIR /XF .env /XD logs /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 goto :error
robocopy "%SRC%\pgsql" "%INST%\pgsql" /MIR /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 goto :error
for %%f in (FacturacionWeb.exe desinstalar.bat LEEME.txt) do (
    if exist "%SRC%\%%f" copy /y "%SRC%\%%f" "%INST%\" >nul || goto :error
)
if exist "%SRC%\opcional" robocopy "%SRC%\opcional" "%INST%\opcional" /MIR /NFL /NDL /NJH /NJS /NP >nul

if defined UPDATE goto :actualizar

:: -- 3. Puertos libres -----------------------------------------------------------
echo [3/7] Buscando puertos libres...
set "WEB_PORT="
for %%p in (8000 8080 8800 8888 9000) do if not defined WEB_PORT call :libre %%p WEB_PORT
set "DB_PORT="
for %%p in (5544 5545 5546 5547 5548) do if not defined DB_PORT call :libre %%p DB_PORT
if not defined WEB_PORT ( echo ERROR: no hay un puerto libre para la web. & goto :error )
if not defined DB_PORT ( echo ERROR: no hay un puerto libre para la base de datos. & goto :error )
echo        Web: %WEB_PORT%   Base de datos: %DB_PORT%

:: -- 4. Base de datos ------------------------------------------------------------
echo [4/7] Creando la base de datos...
for /f %%s in ('powershell -NoProfile -Command "$c = [char[]]'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789'; $b = New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); -join ($b | ForEach-Object { $c[$_ %% $c.Length] })"') do set "DB_PASS=%%s"
for /f %%s in ('powershell -NoProfile -Command "$c = [char[]]'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789'; $b = New-Object byte[] 64; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); -join ($b | ForEach-Object { $c[$_ %% $c.Length] })"') do set "SECRET=%%s"
if not defined DB_PASS goto :error
if not defined SECRET goto :error
if exist "%INST%\data" rmdir /s /q "%INST%\data"
set "PWFILE=%TEMP%\fw-pg-%RANDOM%%RANDOM%.txt"
> "%PWFILE%" echo %DB_PASS%
"%PG%\initdb.exe" -D "%INST%\data" -U postgres -A scram-sha-256 --pwfile="%PWFILE%" -E UTF8 --locale=C >"%LOGS%\initdb.log" 2>&1
set "RC=%errorlevel%"
del /q "%PWFILE%" >nul 2>&1
if not "%RC%"=="0" ( echo ERROR: initdb fallo. Revise %LOGS%\initdb.log & goto :error )
>> "%INST%\data\postgresql.conf" echo.
>> "%INST%\data\postgresql.conf" echo # Facturacion Web (instalacion local)
>> "%INST%\data\postgresql.conf" echo port = %DB_PORT%
>> "%INST%\data\postgresql.conf" echo listen_addresses = 'localhost'
"%PG%\pg_ctl.exe" start -w -t 60 -D "%INST%\data" -l "%LOGS%\postgres.log" >nul || ( echo ERROR: PostgreSQL no inicio. Revise %LOGS%\postgres.log & goto :error )
set "PGPASSWORD=%DB_PASS%"
"%PG%\createdb.exe" -h 127.0.0.1 -p %DB_PORT% -U postgres -E UTF8 -T template0 app_facturas || goto :error
set "PGPASSWORD="

:: -- 5. Configuracion ------------------------------------------------------------
echo [5/7] Escribiendo la configuracion...
(
    echo # Generado por instalar.bat ^(instalacion local de demostracion^)
    echo APP_ENV=production
    echo DB_HOST=127.0.0.1
    echo DB_PORT=%DB_PORT%
    echo DB_NAME=app_facturas
    echo DB_USER=postgres
    echo DB_PASSWORD=%DB_PASS%
    echo DB_SSLMODE=
    echo DB_POOL_SIZE=5
    echo DB_MAX_OVERFLOW=10
    echo DB_SERVERLESS=false
    echo DB_PGBOUNCER=false
    echo SECRET_KEY=%SECRET%
    echo ACCESS_TOKEN_EXPIRE_MINUTES=480
    echo FRONTEND_DIR=
    echo FRONTEND_URL=
    echo CORS_ORIGINS=
    echo DOCS_ENABLED=false
    echo LOGIN_MAX_ATTEMPTS=5
    echo LOGIN_LOCK_MINUTES=5
    echo BIND_HOST=127.0.0.1
    echo BIND_PORT=%WEB_PORT%
    echo FORWARDED_ALLOW_IPS=127.0.0.1
) > "%INST%\app\.env"
(
    echo # Lo lee FacturacionWeb.exe
    echo web_port=%WEB_PORT%
    echo db_port=%DB_PORT%
    echo empresa=demo
) > "%INST%\lanzador.cfg"

:: -- 6. Empresa y usuarios -------------------------------------------------------
echo [6/7] Creando la empresa y los usuarios...
pushd "%INST%\app"
"%BACKEND%" cli init-db >>"%LOGS%\instalar.log" 2>&1 || ( popd & echo ERROR: no se crearon las tablas. Revise %LOGS%\instalar.log & goto :error )
echo.
set "EMPRESA="
set /p "EMPRESA=  Nombre de la empresa [Empresa Demo]: "
if not defined EMPRESA set "EMPRESA=Empresa Demo"
"%BACKEND%" cli create-tenant --code demo --name "%EMPRESA%" --demo || ( popd & goto :error )
"%BACKEND%" cli seed-demo demo || ( popd & goto :error )
echo.
echo   Usuario de la empresa: admin   ^(escriba su clave, minimo 8 caracteres^)
set /a "INTENTOS=0"
:claveadmin
set /a "INTENTOS+=1"
"%BACKEND%" cli create-user demo admin --full-name "Administrador" || ( if !INTENTOS! lss 3 ( goto :claveadmin ) else ( popd & goto :error ) )
echo.
echo   Usuario de la consola /admin: soporte   ^(escriba su clave, minimo 8 caracteres^)
set /a "INTENTOS=0"
:clavesoporte
set /a "INTENTOS+=1"
"%BACKEND%" cli create-superadmin soporte || ( if !INTENTOS! lss 3 ( goto :clavesoporte ) else ( popd & goto :error ) )
popd
goto :accesos

:actualizar
echo [3/7] Configuracion y datos existentes: se conservan
echo [4/7] Iniciando la base de datos...
"%PG%\pg_ctl.exe" start -w -t 60 -D "%INST%\data" -l "%LOGS%\postgres.log" >nul 2>&1
echo [5/7] Actualizando las tablas...
pushd "%INST%\app"
"%BACKEND%" cli init-db >>"%LOGS%\instalar.log" 2>&1 || ( popd & echo ERROR: Revise %LOGS%\instalar.log & goto :error )
popd
echo [6/7] Empresa y usuarios existentes: se conservan

:accesos
:: -- 7. Accesos directos e inicio --------------------------------------------------
echo [7/7] Creando accesos directos...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$w = New-Object -ComObject WScript.Shell;" ^
  "$exe = '%INST%\FacturacionWeb.exe';" ^
  "$menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Facturacion Web';" ^
  "New-Item -ItemType Directory -Force $menu | Out-Null;" ^
  "foreach ($p in @((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Facturacion Web.lnk'), (Join-Path $menu 'Facturacion Web.lnk'))) { $s = $w.CreateShortcut($p); $s.TargetPath = $exe; $s.WorkingDirectory = '%INST%'; $s.IconLocation = $exe; $s.Description = 'Abrir Facturacion Web'; $s.Save() };" ^
  "$s = $w.CreateShortcut((Join-Path $menu 'Detener Facturacion Web.lnk')); $s.TargetPath = $exe; $s.Arguments = '--detener'; $s.WorkingDirectory = '%INST%'; $s.IconLocation = $exe; $s.Save();" ^
  "$s = $w.CreateShortcut((Join-Path $menu 'Desinstalar Facturacion Web.lnk')); $s.TargetPath = '%INST%\desinstalar.bat'; $s.WorkingDirectory = '%INST%'; $s.Save()"

for /f "tokens=2 delims==" %%p in ('findstr /b /c:"web_port=" "%INST%\lanzador.cfg"') do set "WEB_PORT=%%p"
echo.
echo ============================================================================
echo  Listo. Se abre en el navegador: http://127.0.0.1:%WEB_PORT%/demo
echo    Empresa:  demo     Usuario: admin
echo    Consola de empresas: http://127.0.0.1:%WEB_PORT%/admin   ^(usuario soporte^)
echo  Para abrirla despues: acceso directo "Facturacion Web" del Escritorio.
echo  Para detenerla: menu Inicio ^> Facturacion Web ^> Detener Facturacion Web.
echo  Carpeta: %INST%
echo ============================================================================
start "" "%INST%\FacturacionWeb.exe"
pause
exit /b 0

:libre
:: %1 = puerto, %2 = variable: la llena si nadie escucha en ese puerto
netstat -ano -p tcp | findstr /r /c:"[:.]%1 .*LISTENING" >nul 2>&1
if errorlevel 1 set "%2=%1"
exit /b 0

:error
echo.
echo ERROR: la instalacion no termino. Revise los mensajes de arriba y la carpeta %LOGS%
pause
exit /b 1
