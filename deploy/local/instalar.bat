@echo off
setlocal EnableExtensions EnableDelayedExpansion
:: ============================================================================
::  INSTALAR FACTURACION WEB EN ESTE EQUIPO (version local de demostracion)
::
::  Queda como servicios de Windows que arrancan solos al encender el equipo
::  (no hay que dejar ninguna ventana abierta):
::     FacturacionWebDB        base de datos (PostgreSQL portatil, solo localhost)
::     FacturacionWebBackend   servidor: API + pagina web
::  Carpeta:  C:\FacturacionWebDemo
::        FacturacionWeb.exe   <- abre la aplicacion en el navegador (acceso directo)
::        app\  pgsql\  data\  logs\
::  No hace falta instalar Python, Node.js ni PostgreSQL. Pide permisos de
::  Administrador (para crear los servicios).
::
::  Volver a ejecutarlo con una version nueva = actualizar (los datos se conservan).
::  Otra carpeta:  instalar.bat "D:\FacturacionWebDemo"
:: ============================================================================
title Instalar Facturacion Web (local)

net session >nul 2>&1
if errorlevel 1 (
    echo Solicitando permisos de Administrador...
    if "%~1"=="" (
        powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    ) else (
        powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '\"%~1\"' -Verb RunAs"
    )
    exit /b
)

set "SRC=%~dp0"
set "SRC=%SRC:~0,-1%"
set "INST=C:\FacturacionWebDemo"
if not "%~1"=="" set "INST=%~f1"
set "PG=%INST%\pgsql\bin"
set "BACKEND=%INST%\app\FacturacionWebBackend.exe"
set "LOGS=%INST%\logs"
set "SVC_DB=FacturacionWebDB"
set "SVC_WEB=FacturacionWebBackend"

echo ============================================================================
echo  Facturacion Web - instalacion local (servicios de Windows)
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
:: Los servicios no pueden ser de otra instalacion (p. ej. un servidor de produccion en este equipo)
for %%s in (%SVC_WEB% %SVC_DB%) do (
    sc qc %%s >nul 2>&1
    if not errorlevel 1 (
        sc qc %%s | findstr /i /c:"%INST%\\" >nul
        if errorlevel 1 (
            echo ERROR: el servicio %%s ya existe y es de otra instalacion:
            sc qc %%s | findstr /i "BINARY_PATH_NAME"
            echo No se cambia nada. Desinstale esa otra copia o use otro equipo.
            goto :error
        )
    )
)

set "UPDATE="
if exist "%INST%\data\PG_VERSION" set "UPDATE=1"

:: -- 1. Detener lo que este corriendo (actualizacion) ---------------------------
if defined UPDATE (
    echo [1/7] Ya estaba instalada: se detiene para actualizar ^(los datos se conservan^)...
    net stop %SVC_WEB% >nul 2>&1
    net stop %SVC_DB% >nul 2>&1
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

:: -- 4. Base de datos (servicio FacturacionWebDB) ---------------------------------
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
>> "%INST%\data\postgresql.conf" echo logging_collector = on
>> "%INST%\data\postgresql.conf" echo log_directory = 'log'
:: Servicio de un intento anterior que no termino: se vuelve a crear
sc qc %SVC_DB% >nul 2>&1
if not errorlevel 1 (
    net stop %SVC_DB% >nul 2>&1
    "%PG%\pg_ctl.exe" unregister -N %SVC_DB% >nul 2>&1
)
:: El servicio de PostgreSQL corre como NETWORK SERVICE: necesita escribir en data\
icacls "%INST%\data" /grant "*S-1-5-20:(OI)(CI)F" /T /Q >nul || goto :error
"%PG%\pg_ctl.exe" register -N %SVC_DB% -D "%INST%\data" -S auto -w || ( echo ERROR: no se pudo crear el servicio %SVC_DB%. & goto :error )
sc description %SVC_DB% "Facturacion Web (demostracion): base de datos PostgreSQL local" >nul
sc failure %SVC_DB% reset= 86400 actions= restart/30000/restart/60000/restart/300000 >nul
net start %SVC_DB% >nul || ( echo ERROR: no inicio el servicio %SVC_DB%. Revise %INST%\data\log & goto :error )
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
:: Solo Administradores y SYSTEM (el servicio) leen el .env: tiene la clave de la base
icacls "%INST%\app\.env" /inheritance:r /grant:r "*S-1-5-32-544:F" "*S-1-5-18:F" >nul
(
    echo # Lo lee FacturacionWeb.exe
    echo modo=servicio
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
goto :servicio

:actualizar
echo [3/7] Configuracion y datos existentes: se conservan
echo [4/7] Iniciando la base de datos...
net start %SVC_DB% >nul 2>&1
echo [5/7] Actualizando las tablas...
pushd "%INST%\app"
"%BACKEND%" cli init-db >>"%LOGS%\instalar.log" 2>&1 || ( popd & echo ERROR: Revise %LOGS%\instalar.log & goto :error )
popd
echo        Empresa y usuarios existentes: se conservan

:servicio
:: -- 7. Servicio del servidor y accesos directos ----------------------------------
echo [7/7] Instalando el servicio %SVC_WEB% y los accesos directos...
sc qc %SVC_WEB% >nul 2>&1
if errorlevel 1 (
    "%BACKEND%" --startup auto install >>"%LOGS%\instalar.log" 2>&1 || ( echo ERROR: no se pudo crear el servicio %SVC_WEB%. & goto :error )
)
sc config %SVC_WEB% start= auto depend= %SVC_DB% >nul
sc failure %SVC_WEB% reset= 86400 actions= restart/30000/restart/60000/restart/300000 >nul
net start %SVC_WEB% >nul 2>&1

:: Accesos directos para todos los usuarios del equipo
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$w = New-Object -ComObject WScript.Shell;" ^
  "$exe = '%INST%\FacturacionWeb.exe';" ^
  "$menu = Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'Facturacion Web';" ^
  "New-Item -ItemType Directory -Force $menu | Out-Null;" ^
  "foreach ($p in @((Join-Path ([Environment]::GetFolderPath('CommonDesktopDirectory')) 'Facturacion Web.lnk'), (Join-Path $menu 'Facturacion Web.lnk'))) { $s = $w.CreateShortcut($p); $s.TargetPath = $exe; $s.WorkingDirectory = '%INST%'; $s.IconLocation = $exe; $s.Description = 'Abrir Facturacion Web'; $s.Save() };" ^
  "$s = $w.CreateShortcut((Join-Path $menu 'Detener Facturacion Web.lnk')); $s.TargetPath = $exe; $s.Arguments = '--detener'; $s.WorkingDirectory = '%INST%'; $s.IconLocation = $exe; $s.Save();" ^
  "$s = $w.CreateShortcut((Join-Path $menu 'Desinstalar Facturacion Web.lnk')); $s.TargetPath = '%INST%\desinstalar.bat'; $s.WorkingDirectory = '%INST%'; $s.Save()"

for /f "tokens=2 delims==" %%p in ('findstr /b /c:"web_port=" "%INST%\lanzador.cfg"') do set "WEB_PORT=%%p"
echo        Esperando a que el servidor responda...
powershell -NoProfile -Command "for ($i = 0; $i -lt 60; $i++) { try { Invoke-RestMethod http://127.0.0.1:%WEB_PORT%/api/health -TimeoutSec 2 | Out-Null; exit 0 } catch { Start-Sleep 1 } }; exit 1"
if errorlevel 1 echo        AVISO: el servidor aun no responde. Revise %INST%\app\logs\backend.log
echo.
echo ============================================================================
echo  Listo. Quedo como servicio de Windows: arranca solo al encender el equipo.
echo    Direccion: http://127.0.0.1:%WEB_PORT%/demo
echo    Empresa:  demo     Usuario: admin
echo    Consola de empresas: http://127.0.0.1:%WEB_PORT%/admin   ^(usuario soporte^)
echo  Para abrirla: acceso directo "Facturacion Web" del Escritorio.
echo  Carpeta: %INST%
echo ============================================================================
:: Se abre con el usuario normal (explorer), no como Administrador
explorer.exe "%INST%\FacturacionWeb.exe"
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
