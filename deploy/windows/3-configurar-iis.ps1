<#
  PASO 3 - IIS como puerta de entrada HTTPS hacia el backend (127.0.0.1:8000)

  Instala IIS, URL Rewrite y Application Request Routing (ARR), crea el sitio "FacturacionWeb"
  con el dominio indicado y escribe su web.config (proxy inverso + redireccion a HTTPS).
  El certificado se pone despues con win-acme (Let's Encrypt), ver DEPLOY_WINDOWS.md.

  Uso (PowerShell como Administrador):
     powershell -ExecutionPolicy Bypass -File .\3-configurar-iis.ps1 -Dominio facturas.miempresa.com
     # Opcional: /admin solo desde ciertas IP publicas (oficina, VPN)
     powershell -ExecutionPolicy Bypass -File .\3-configurar-iis.ps1 -Dominio facturas.miempresa.com -AdminIPs "181.1.2.3,190.4.5.6"
#>
param(
    [Parameter(Mandatory = $true)][string]$Dominio,
    [string]$AdminIPs = "",
    [int]$BackendPort = 8000,
    [string]$SitePath = "C:\inetpub\facturacion",
    [string]$SiteName = "FacturacionWeb"
)
$ErrorActionPreference = "Stop"
$AppCmd = "$env:windir\System32\inetsrv\appcmd.exe"

# -- 1. IIS --------------------------------------------------------------------
Write-Host "[1/6] IIS..."
if (Get-Command Install-WindowsFeature -ErrorAction SilentlyContinue) {
    Install-WindowsFeature Web-Server, Web-Mgmt-Console, Web-Http-Redirect, Web-Http-Logging, Web-Stat-Compression, Web-Filtering | Out-Null
} else {
    Enable-WindowsOptionalFeature -Online -NoRestart -FeatureName IIS-WebServerRole, IIS-WebServer, IIS-ManagementConsole, IIS-HttpLogging, IIS-RequestFiltering, IIS-HttpCompressionStatic | Out-Null
}

# -- 2. URL Rewrite + ARR --------------------------------------------------------
function Install-Msi([string]$name, [string]$url) {
    $msi = Join-Path $env:TEMP ([IO.Path]::GetFileName($url))
    Write-Host "       Descargando $name..."
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest $url -OutFile $msi -UseBasicParsing
    $p = Start-Process msiexec.exe -ArgumentList "/i `"$msi`" /qn /norestart" -Wait -PassThru
    if ($p.ExitCode -notin 0, 3010) { throw "$name no se instalo (codigo $($p.ExitCode)). Instalelo a mano: $url" }
}
Write-Host "[2/6] URL Rewrite y ARR..."
if (-not (Test-Path "$env:windir\System32\inetsrv\rewrite.dll")) {
    Install-Msi "URL Rewrite 2.1" "https://download.microsoft.com/download/1/2/8/128E2E22-C1B9-44A4-BE2A-5859ED1D4592/rewrite_amd64_en-US.msi"
}
if (-not (Test-Path "$env:ProgramFiles\IIS\Application Request Routing\requestRouter.dll")) {
    Install-Msi "Application Request Routing 3" "https://download.microsoft.com/download/E/9/8/E9849D6A-020E-47E4-9FD0-A023E99B54EB/requestRouter_amd64.msi"
}

# -- 3. ARR como proxy ------------------------------------------------------------
Write-Host "[3/6] Proxy de ARR..."
& $AppCmd set config -section:system.webServer/proxy /enabled:"True" /preserveHostHeader:"True" `
    /reverseRewriteHostInResponseHeaders:"False" /includePortInXForwardedFor:"False" /timeout:"00:02:00" /commit:apphost | Out-Null
$vars = & $AppCmd list config -section:system.webServer/rewrite/allowedServerVariables
if (-not ($vars -match "HTTP_X_FORWARDED_PROTO")) {
    & $AppCmd set config -section:system.webServer/rewrite/allowedServerVariables /+"[name='HTTP_X_FORWARDED_PROTO']" /commit:apphost | Out-Null
}

# -- 4. web.config ---------------------------------------------------------------
Write-Host "[4/6] web.config en $SitePath"
New-Item -ItemType Directory -Force (Join-Path $SitePath ".well-known\acme-challenge") | Out-Null
$adminRule = ""
if ($AdminIPs.Trim()) {
    $ips = ($AdminIPs -split "[,; ]+" | Where-Object { $_ } | ForEach-Object { [regex]::Escape($_.Trim()) }) -join "|"
    $adminRule = @"
        <rule name="admin-solo-ips" stopProcessing="true">
          <match url="^(admin|api/admin)(/|$)" />
          <conditions><add input="{REMOTE_ADDR}" pattern="^($ips)$" negate="true" /></conditions>
          <action type="CustomResponse" statusCode="403" statusReason="Forbidden" statusDescription="Acceso restringido" />
        </rule>
"@
}
$webConfig = @"
<?xml version="1.0" encoding="UTF-8"?>
<!-- Generado por instalar\3-configurar-iis.ps1: IIS publica el backend local con HTTPS -->
<configuration>
  <system.webServer>
    <rewrite>
      <rules>
        <!-- Validacion de Let's Encrypt (win-acme) -->
        <rule name="acme" stopProcessing="true">
          <match url="^\.well-known/acme-challenge/" />
          <action type="None" />
        </rule>
$adminRule        <rule name="http-a-https" stopProcessing="true">
          <match url="(.*)" />
          <conditions><add input="{HTTPS}" pattern="off" ignoreCase="true" /></conditions>
          <action type="Redirect" url="https://{HTTP_HOST}/{R:1}" redirectType="Permanent" />
        </rule>
        <rule name="backend" stopProcessing="true">
          <match url="(.*)" />
          <serverVariables><set name="HTTP_X_FORWARDED_PROTO" value="https" /></serverVariables>
          <action type="Rewrite" url="http://127.0.0.1:$BackendPort/{R:1}" />
        </rule>
      </rules>
    </rewrite>
    <security>
      <requestFiltering removeServerHeader="true" allowDoubleEscaping="true">
        <requestLimits maxAllowedContentLength="52428800" />
      </requestFiltering>
    </security>
    <httpProtocol>
      <customHeaders>
        <remove name="X-Powered-By" />
        <add name="Strict-Transport-Security" value="max-age=31536000" />
        <add name="X-Content-Type-Options" value="nosniff" />
      </customHeaders>
    </httpProtocol>
    <httpErrors existingResponse="PassThrough" />
    <staticContent>
      <mimeMap fileExtension="." mimeType="text/plain" />
    </staticContent>
  </system.webServer>
</configuration>
"@
[IO.File]::WriteAllText((Join-Path $SitePath "web.config"), $webConfig, (New-Object Text.UTF8Encoding $false))
# web.config para servir los archivos sin extension de la validacion
@"
<?xml version="1.0" encoding="UTF-8"?>
<configuration><system.webServer><rewrite><rules><clear /></rules></rewrite></system.webServer></configuration>
"@ | Set-Content -Encoding ascii (Join-Path $SitePath ".well-known\acme-challenge\web.config")

# -- 5. Sitio --------------------------------------------------------------------
Write-Host "[5/6] Sitio $SiteName ($Dominio)"
Import-Module WebAdministration
if (Get-Website -Name "Default Web Site" -ErrorAction SilentlyContinue) { Stop-Website "Default Web Site" -ErrorAction SilentlyContinue }
if (-not (Get-Website -Name $SiteName -ErrorAction SilentlyContinue)) {
    New-Website -Name $SiteName -PhysicalPath $SitePath -Port 80 -HostHeader $Dominio | Out-Null
} else {
    Set-ItemProperty "IIS:\Sites\$SiteName" -Name physicalPath -Value $SitePath
}
# El sitio no ejecuta codigo: no necesita pool .NET ni que se recicle
Set-ItemProperty "IIS:\AppPools\$SiteName" -Name managedRuntimeVersion -Value "" -ErrorAction SilentlyContinue
Start-Website $SiteName -ErrorAction SilentlyContinue

# -- 6. Firewall de Windows ----------------------------------------------------------
Write-Host "[6/6] Firewall de Windows (80 y 443)"
if (-not (Get-NetFirewallRule -DisplayName "Facturacion Web HTTP/HTTPS" -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName "Facturacion Web HTTP/HTTPS" -Direction Inbound -Protocol TCP -LocalPort 80, 443 -Action Allow | Out-Null
}

Write-Host ""
Write-Host "Listo. Falta el certificado HTTPS:" -ForegroundColor Green
Write-Host "  1. El DNS de $Dominio debe apuntar a la IP publica de la VM (y el NSG de Azure abrir 80 y 443)."
Write-Host "  2. Descargue win-acme (https://www.win-acme.com), ejecute wacs.exe como Administrador y elija"
Write-Host "     'N: Create certificate (default settings)' > el sitio $SiteName. Queda con renovacion automatica."
Write-Host "  3. Pruebe https://$Dominio/api/health"
