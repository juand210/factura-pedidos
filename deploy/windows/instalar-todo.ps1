<#
  Instalacion completa en la VM (lo ejecuta INSTALAR.bat como Administrador).
  Encadena los pasos 1 a 4 e instala PostgreSQL 16 si la VM no lo tiene.
#>
param(
    [string]$Dominio = "",
    [string]$PgVersion = "16.11-1"
)
$ErrorActionPreference = "Stop"
$App = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

function Invoke-Step([string]$title, [string]$file, [string[]]$arguments) {
    Write-Host ""
    Write-Host "=== $title ===" -ForegroundColor Cyan
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot $file) @arguments
    if ($LASTEXITCODE -ne 0) { throw "No termino: $title" }
}
function ConvertTo-Plain([Security.SecureString]$s) {
    (New-Object Net.NetworkCredential("", $s)).Password
}

try {
    if (-not (Test-Path "$App\FacturacionWebBackend.exe")) { throw "No esta FacturacionWebBackend.exe. Descomprima el paquete completo." }
    Write-Host "Carpeta: $App"
    if (-not $Dominio) { $Dominio = (Read-Host "Dominio de la pagina (ej. facturas.suempresa.com)").Trim() }
    if ($Dominio -notmatch '^([A-Za-z0-9-]+\.)+[A-Za-z]{2,}$') { throw "Dominio invalido: '$Dominio' (sin https:// ni barras)" }

    # Disco de datos: F: si existe. En las VM de Azure D: suele ser el disco TEMPORAL (se borra): no se usa.
    $data = if (Test-Path "F:\") { "F:" } else { "C:" }
    if ($data -eq "C:") { Write-Host "AVISO: no hay disco de datos F:. La base y los respaldos quedan en C:." -ForegroundColor Yellow }

    # -- PostgreSQL -----------------------------------------------------------------
    Write-Host ""
    Write-Host "=== PostgreSQL ===" -ForegroundColor Cyan
    if (Get-Service "postgresql-x64-*" -ErrorAction SilentlyContinue) {
        Write-Host "Ya esta instalado."
    } else {
        $p1 = ConvertTo-Plain (Read-Host "Clave NUEVA para el usuario 'postgres' (guardela)" -AsSecureString)
        $p2 = ConvertTo-Plain (Read-Host "Repita la clave" -AsSecureString)
        if ($p1 -cne $p2) { throw "Las claves no coinciden" }
        if ($p1 -notmatch '^[A-Za-z0-9._-]{10,}$') { throw "Use minimo 10 caracteres: letras, numeros, punto, guion o guion bajo" }
        $work = Join-Path $env:TEMP ("pg-" + [Guid]::NewGuid().ToString("N"))
        New-Item -ItemType Directory $work | Out-Null
        # La carpeta tiene la clave en un archivo de opciones: solo Administradores y SYSTEM
        icacls $work /inheritance:r /grant:r "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" | Out-Null
        try {
            $exe = Join-Path $work "postgresql.exe"
            Write-Host "Descargando PostgreSQL $PgVersion (unos 350 MB)..."
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            $ProgressPreference = "SilentlyContinue"
            Invoke-WebRequest "https://get.enterprisedb.com/postgresql/postgresql-$PgVersion-windows-x64.exe" -OutFile $exe -UseBasicParsing
            $sig = Get-AuthenticodeSignature $exe
            if ($sig.Status -ne "Valid" -or $sig.SignerCertificate.Subject -notmatch "EnterpriseDB") { throw "La firma del instalador de PostgreSQL no es valida" }
            $opt = Join-Path $work "opciones.txt"
            @("mode=unattended", "unattendedmodeui=none", "superpassword=$p1", "serverport=5432",
              "datadir=$data\PostgreSQL\16\data", "disable-components=stackbuilder,pgAdmin") | Set-Content -Encoding ascii $opt
            Write-Host "Instalando (tarda unos minutos)..."
            $p = Start-Process $exe -ArgumentList "--optionfile `"$opt`"" -Wait -PassThru
            if ($p.ExitCode -ne 0) { throw "El instalador de PostgreSQL termino con codigo $($p.ExitCode)" }
        } finally {
            Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
        }
        # La base solo escucha en la misma VM
        $env:PGPASSWORD = $p1
        try {
            & "$env:ProgramFiles\PostgreSQL\16\bin\psql.exe" -h 127.0.0.1 -U postgres -d postgres -v ON_ERROR_STOP=1 -qc "ALTER SYSTEM SET listen_addresses = 'localhost'"
            if ($LASTEXITCODE -ne 0) { throw "No se pudo configurar PostgreSQL" }
        } finally { Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue }
        Restart-Service "postgresql-x64-16" -Force
        Write-Host "PostgreSQL instalado."
    }

    # -- Pasos 1 a 4 ------------------------------------------------------------------
    Invoke-Step "1/4 Base de datos" "1-crear-base.ps1" @()
    Write-Host ""
    Write-Host "=== 2/4 Servicio de Windows ===" -ForegroundColor Cyan
    & cmd.exe /c "`"$PSScriptRoot\2-instalar-servicio.bat`" /auto"
    if ($LASTEXITCODE -ne 0) { throw "No termino: 2/4 Servicio de Windows" }
    Invoke-Step "3/4 IIS" "3-configurar-iis.ps1" @("-Dominio", $Dominio)
    Invoke-Step "4/4 Respaldo diario" "4-programar-respaldo.ps1" @("-Destino", "$data\Respaldos\postgres")

    Write-Host ""
    Write-Host "=== Superadministrador de /admin ===" -ForegroundColor Cyan
    if ((Read-Host "Crear o cambiar la clave del usuario 'soporte'? (S/N)") -match '^[sS]') {
        Push-Location $App
        try { & "$App\FacturacionWebBackend.exe" cli create-superadmin soporte } finally { Pop-Location }
        if ($LASTEXITCODE -ne 0) { Write-Host "No se creo. Repita: FacturacionWebBackend.exe cli create-superadmin soporte" -ForegroundColor Yellow }
    }

    Write-Host ""
    Write-Host "INSTALACION TERMINADA" -ForegroundColor Green
    Write-Host "Falta el certificado HTTPS (win-acme, explicado arriba en el paso 3/4)."
    Write-Host "Despues entre a https://$Dominio/admin"
    Write-Host "Para traer los datos de Neon: 5-traer-datos-neon.ps1"
} catch {
    Write-Host ""
    Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Corrija y vuelva a ejecutar INSTALAR.bat: lo ya hecho se conserva."
    exit 1
}
