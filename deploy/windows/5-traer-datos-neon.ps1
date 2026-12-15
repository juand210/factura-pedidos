<#
  OPCIONAL - Pasa todos los datos de Neon (Vercel) a PostgreSQL de este servidor, una sola vez.

  En Neon SOLO LEE. La base local se reemplaza unicamente si todavia no tiene empresas.
  Antes: detenga los migradores y avise que no se use la web de Vercel, para no perder cambios.

  Uso (PowerShell como Administrador):
     powershell -ExecutionPolicy Bypass -File .\5-traer-datos-neon.ps1
#>
param(
    [string]$PgBin = "",
    [string]$DbName = "app_facturas",
    [string]$DbUser = "appfacturas",
    [int]$DbPort = 5432,
    [switch]$SinServicio      # no detiene ni inicia el servicio (pruebas)
)
$ErrorActionPreference = "Stop"
$Service = "FacturacionWebBackend"
if (-not $PgBin) {
    $PgBin = Get-ChildItem "$env:ProgramFiles\PostgreSQL\*\bin\psql.exe" -ErrorAction SilentlyContinue |
        Sort-Object { [int]($_.Directory.Parent.Name -replace '\D', '') } -Descending |
        Select-Object -First 1 | ForEach-Object { $_.DirectoryName }
}
if (-not $PgBin -or -not (Test-Path "$PgBin\pg_dump.exe")) { throw "No se encontro PostgreSQL. Indique -PgBin" }

$url = $env:NEON_DATABASE_URL
if (-not $url) { $url = Read-Host "Cadena de conexion de Neon (postgresql://...)" }
if ($url -notmatch "(postgres(ql)?://[^\s'`"]+)") { throw "No es una cadena de conexion valida" }
# pg_dump necesita la conexion directa, no el pooler
$url = $Matches[1] -replace '-pooler\.', '.'

if (-not $env:PGPASSWORD) {
    $s = Read-Host "Clave del usuario 'postgres' de este servidor" -AsSecureString
    $localPass = (New-Object Net.NetworkCredential("", $s)).Password
} else { $localPass = $env:PGPASSWORD }
$dump = Join-Path $env:TEMP ("neon-" + [Guid]::NewGuid().ToString("N") + ".dump")

function Invoke-Local([string]$db, [string]$sql) {
    $out = & "$PgBin\psql.exe" -h 127.0.0.1 -p $DbPort -U postgres -d $db -v ON_ERROR_STOP=1 -qtAc $sql
    if ($LASTEXITCODE -ne 0) { throw "psql fallo: $sql" }
    return $out
}
function Get-Tenants {
    if ((Invoke-Local $DbName "SELECT to_regclass('public.tenants') IS NOT NULL") -eq "t") {
        return [int](Invoke-Local $DbName "SELECT count(*) FROM public.tenants")
    }
    return 0
}

$stopped = $false
try {
    $env:PGPASSWORD = $localPass
    $n = Get-Tenants
    if ($n -gt 0) { throw "La base local ya tiene $n empresa(s): no se reemplaza, para no perder datos." }

    Write-Host "[1/3] Leyendo Neon..."
    Remove-Item Env:PGPASSWORD
    & "$PgBin\pg_dump.exe" -Fc --no-owner --no-privileges -f $dump -d $url
    if ($LASTEXITCODE -ne 0) { throw "pg_dump fallo. Si dice 'server version mismatch', la base de Neon es de una version mas nueva que $PgBin" }
    $env:PGPASSWORD = $localPass

    Write-Host "[2/3] Cargando en $DbName..."
    if (-not $SinServicio -and (Get-Service $Service -ErrorAction SilentlyContinue)) { Stop-Service $Service -Force; $stopped = $true }
    Invoke-Local "postgres" "DROP DATABASE $DbName WITH (FORCE)" | Out-Null
    Invoke-Local "postgres" "CREATE DATABASE $DbName OWNER $DbUser ENCODING 'UTF8' TEMPLATE template0" | Out-Null
    Invoke-Local $DbName "ALTER SCHEMA public OWNER TO $DbUser" | Out-Null
    & "$PgBin\pg_restore.exe" -h 127.0.0.1 -p $DbPort -U postgres -d $DbName --no-owner --no-privileges --role=$DbUser --single-transaction $dump
    if ($LASTEXITCODE -ne 0) { throw "pg_restore fallo. Neon no se modifico: corrija y vuelva a ejecutar." }

    Write-Host "[3/3] Empresas cargadas: $(Get-Tenants)"
    Write-Host "Listo. En cada migrador cambie la URL del backend por el dominio nuevo (la clave es la misma)." -ForegroundColor Green
} finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    Remove-Item $dump -Force -ErrorAction SilentlyContinue
    if ($stopped) { Start-Service $Service }
}
