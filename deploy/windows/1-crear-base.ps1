<#
  PASO 1 - Base de datos PostgreSQL local de la VM y archivo .env

  Requiere PostgreSQL 16 ya instalado como servicio de Windows (instalador de EDB).
  Crea el usuario "appfacturas" y la base "app_facturas" (si no existen), genera una clave
  aleatoria para ese usuario y un SECRET_KEY, y escribe el .env junto a FacturacionWebBackend.exe.

  Uso (PowerShell como Administrador, desde C:\FacturacionWeb\instalar):
     powershell -ExecutionPolicy Bypass -File .\1-crear-base.ps1
     powershell -ExecutionPolicy Bypass -File .\1-crear-base.ps1 -Force   # rehace el .env (nueva clave)
#>
param(
    [string]$PgBin = "",
    [string]$DbName = "app_facturas",
    [string]$DbUser = "appfacturas",
    [int]$DbPort = 5432,
    [switch]$Force
)
$ErrorActionPreference = "Stop"
# Paquete compilado: el .env va en la carpeta del .exe (C:\FacturacionWeb\.env)
$App = Resolve-Path (Join-Path $PSScriptRoot "..")
$EnvFile = Join-Path $App ".env"

function New-Secret([int]$len) {
    $chars = [char[]]"ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"
    $bytes = New-Object byte[] $len
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    -join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] })
}

# -- psql ----------------------------------------------------------------------
if (-not $PgBin) {
    $PgBin = Get-ChildItem "$env:ProgramFiles\PostgreSQL\*\bin\psql.exe" -ErrorAction SilentlyContinue |
        Sort-Object { [int]($_.Directory.Parent.Name -replace '\D', '') } -Descending |
        Select-Object -First 1 | ForEach-Object { $_.DirectoryName }
}
$Psql = Join-Path $PgBin "psql.exe"
if (-not (Test-Path $Psql)) { throw "No se encontro psql.exe. Instale PostgreSQL 16 o indique -PgBin 'C:\Program Files\PostgreSQL\16\bin'" }
Write-Host "PostgreSQL: $PgBin"

if ((Test-Path $EnvFile) -and -not $Force) {
    Write-Host "Ya existe $EnvFile (use -Force para regenerarlo). No se cambia nada." -ForegroundColor Yellow
    exit 0
}

$pgPass = Read-Host "Clave del usuario 'postgres' (la que puso al instalar PostgreSQL)" -AsSecureString
$env:PGPASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($pgPass))
$env:PGCLIENTENCODING = "UTF8"

function Invoke-Psql([string]$db, [string]$sql) {
    $out = & $Psql -h 127.0.0.1 -p $DbPort -U postgres -d $db -v ON_ERROR_STOP=1 -tAc $sql
    if ($LASTEXITCODE -ne 0) { throw "psql fallo: $sql" }
    return $out
}

$appPass = New-Secret 32
try {
    if (Invoke-Psql "postgres" "SELECT 1 FROM pg_roles WHERE rolname = '$DbUser'") {
        Write-Host "Usuario $DbUser existe: se le asigna una clave nueva"
        Invoke-Psql "postgres" "ALTER ROLE $DbUser WITH LOGIN PASSWORD '$appPass'" | Out-Null
    } else {
        Invoke-Psql "postgres" "CREATE ROLE $DbUser WITH LOGIN PASSWORD '$appPass'" | Out-Null
        Write-Host "Usuario $DbUser creado"
    }
    if (Invoke-Psql "postgres" "SELECT 1 FROM pg_database WHERE datname = '$DbName'") {
        Write-Host "Base $DbName ya existe (no se toca su contenido)"
    } else {
        Invoke-Psql "postgres" "CREATE DATABASE $DbName OWNER $DbUser ENCODING 'UTF8' TEMPLATE template0" | Out-Null
        Write-Host "Base $DbName creada"
    }
    # La app crea un esquema por empresa: el usuario debe ser dueno de la base y de public
    Invoke-Psql $DbName "ALTER SCHEMA public OWNER TO $DbUser" | Out-Null
    Invoke-Psql $DbName "GRANT ALL ON DATABASE $DbName TO $DbUser" | Out-Null

    $listen = Invoke-Psql "postgres" "SHOW listen_addresses"
    $hba = Invoke-Psql "postgres" "SHOW hba_file"
} finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}

# -- .env -----------------------------------------------------------------------
if (Test-Path $EnvFile) { Copy-Item $EnvFile "$EnvFile.$(Get-Date -Format yyyyMMddHHmmss).bak" }
$secret = New-Secret 64
$content = @"
# Generado por deploy\windows\1-crear-base.ps1 el $(Get-Date -Format "yyyy-MM-dd HH:mm")
# Servidor: VM Windows en Azure, PostgreSQL local, IIS delante con HTTPS.
APP_ENV=production

DB_HOST=127.0.0.1
DB_PORT=$DbPort
DB_NAME=$DbName
DB_USER=$DbUser
DB_PASSWORD=$appPass
DB_SSLMODE=
DB_POOL_SIZE=10
DB_MAX_OVERFLOW=20
DB_SERVERLESS=false
DB_PGBOUNCER=false

SECRET_KEY=$secret
ACCESS_TOKEN_EXPIRE_MINUTES=480

# Web, /api y /admin en el mismo dominio (vacio = carpeta web\ junto al .exe)
FRONTEND_DIR=
FRONTEND_URL=
CORS_ORIGINS=
DOCS_ENABLED=false

LOGIN_MAX_ATTEMPTS=5
LOGIN_LOCK_MINUTES=5

# Servicio de Windows (servicio.py): solo local, internet entra por IIS
BIND_HOST=127.0.0.1
BIND_PORT=8000
FORWARDED_ALLOW_IPS=127.0.0.1
"@
[IO.File]::WriteAllText($EnvFile, $content, (New-Object Text.UTF8Encoding $false))

# Solo Administradores y SYSTEM pueden leer el .env (tiene la clave de la base)
icacls $EnvFile /inheritance:r /grant:r "*S-1-5-32-544:F" "*S-1-5-18:F" | Out-Null

Write-Host ""
Write-Host "Listo: $EnvFile" -ForegroundColor Green
Write-Host "  listen_addresses = $listen"
if ($listen -notmatch '^(localhost|127\.0\.0\.1)$') {
    Write-Host "  RECOMENDADO: en postgresql.conf poner  listen_addresses = 'localhost'  y reiniciar el servicio de PostgreSQL." -ForegroundColor Yellow
    Write-Host "  (La base no debe quedar expuesta a internet; solo el backend local la usa.)" -ForegroundColor Yellow
}
Write-Host "  pg_hba.conf: $hba"
Write-Host "Siguiente paso: 2-instalar-servicio.bat"
