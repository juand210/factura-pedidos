<#
  Respaldo de la base PostgreSQL de Facturacion y Pedidos (lo ejecuta la tarea programada del paso 4).

  - pg_dump en formato custom (-Fc) de toda la base (todas las empresas) en F:\Respaldos\postgres (o C: si no hay F:)
    (o -Destino). Conserva los ultimos -Dias dias.
  - Si el .env (C:\FacturacionWeb\.env) tiene BACKUP_AZURE_SAS_URL (SAS de un contenedor de Azure Blob Storage con
    permiso de escritura), sube ademas una copia fuera de la VM.
  - Deja el resultado en respaldo.log junto a los respaldos.

  Restaurar (ver DEPLOY_WINDOWS.md):
     pg_restore -h 127.0.0.1 -U postgres -d app_facturas --clean --if-exists <archivo>.dump
#>
param(
    [string]$Destino = $(if (Test-Path "F:\") { "F:\Respaldos\postgres" } else { "C:\Respaldos\postgres" }),
    [int]$Dias = 15,
    [string]$PgBin = ""
)
$ErrorActionPreference = "Stop"
$EnvFile = Join-Path (Resolve-Path (Join-Path $PSScriptRoot "..")) ".env"

function Read-Env([string]$name, [string]$default = "") {
    $line = Get-Content $EnvFile -Encoding UTF8 | Where-Object { $_ -match "^\s*$name\s*=" } | Select-Object -First 1
    if (-not $line) { return $default }
    $v = ($line -split "=", 2)[1]
    $v = ($v -split "\s+#", 2)[0].Trim().Trim('"').Trim("'")
    if ($v) { return $v } else { return $default }
}

New-Item -ItemType Directory -Force $Destino | Out-Null
$Log = Join-Path $Destino "respaldo.log"
function Write-Log([string]$msg) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $msg" | Tee-Object -FilePath $Log -Append }

try {
    if (-not $PgBin) {
        $PgBin = Get-ChildItem "$env:ProgramFiles\PostgreSQL\*\bin\pg_dump.exe" -ErrorAction SilentlyContinue |
            Sort-Object { [int]($_.Directory.Parent.Name -replace '\D', '') } -Descending |
            Select-Object -First 1 | ForEach-Object { $_.DirectoryName }
    }
    $PgDump = Join-Path $PgBin "pg_dump.exe"
    if (-not (Test-Path $PgDump)) { throw "No se encontro pg_dump.exe (indique -PgBin)" }

    $db = Read-Env "DB_NAME" "app_facturas"
    $file = Join-Path $Destino ("{0}_{1}.dump" -f $db, (Get-Date -Format "yyyyMMdd_HHmmss"))
    $env:PGPASSWORD = Read-Env "DB_PASSWORD"
    & $PgDump -h (Read-Env "DB_HOST" "127.0.0.1") -p (Read-Env "DB_PORT" "5432") -U (Read-Env "DB_USER" "appfacturas") `
        -d $db -Fc -Z 6 -f $file
    if ($LASTEXITCODE -ne 0) { throw "pg_dump termino con codigo $LASTEXITCODE" }
    $mb = [math]::Round((Get-Item $file).Length / 1MB, 1)
    Write-Log "OK $file ($mb MB)"

    # Copia fuera de la VM (Azure Blob Storage)
    $sas = Read-Env "BACKUP_AZURE_SAS_URL"
    if ($sas) {
        $parts = $sas -split "\?", 2
        $url = "{0}/{1}?{2}" -f $parts[0].TrimEnd("/"), [IO.Path]::GetFileName($file), $parts[1]
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-RestMethod -Method Put -Uri $url -InFile $file -ContentType "application/octet-stream" `
            -Headers @{ "x-ms-blob-type" = "BlockBlob" } -TimeoutSec 3600 | Out-Null
        Write-Log "OK copia en Azure Blob ($($parts[0]))"
    }

    # Retencion local
    Get-ChildItem $Destino -Filter "*.dump" | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-$Dias) } |
        ForEach-Object { Remove-Item $_.FullName -Force; Write-Log "Borrado por antiguedad: $($_.Name)" }
} catch {
    Write-Log "ERROR $($_.Exception.Message)"
    exit 1
} finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}
