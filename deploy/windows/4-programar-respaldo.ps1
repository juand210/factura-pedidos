<#
  PASO 4 - Tarea programada de Windows que respalda PostgreSQL todos los dias.

  Uso (PowerShell como Administrador):
     powershell -ExecutionPolicy Bypass -File .\4-programar-respaldo.ps1
     powershell -ExecutionPolicy Bypass -File .\4-programar-respaldo.ps1 -Hora 02:00 -Destino "F:\Respaldos\postgres" -Dias 30
  Probar ya:  Start-ScheduledTask -TaskName "Respaldo Facturacion Web"
#>
param(
    [string]$Hora = "02:00",
    [string]$Destino = "",
    [int]$Dias = 15
)
$ErrorActionPreference = "Stop"
# En las VM de Azure D: suele ser el disco temporal (se borra): por defecto F: (disco de datos) o C:
if (-not $Destino) { $Destino = if (Test-Path "F:\") { "F:\Respaldos\postgres" } else { "C:\Respaldos\postgres" } }
$Script = Join-Path $PSScriptRoot "respaldo-postgres.ps1"
$TaskName = "Respaldo Facturacion Web"

$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$Script`" -Destino `"$Destino`" -Dias $Dias"
$trigger = New-ScheduledTaskTrigger -Daily -At $Hora
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 3) `
    -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 15)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal `
    -Settings $settings -Description "pg_dump diario de la base de Facturacion y Pedidos Web" -Force | Out-Null

New-Item -ItemType Directory -Force $Destino | Out-Null
# Solo Administradores y SYSTEM ven los respaldos (tienen todos los datos de las empresas)
icacls $Destino /inheritance:r /grant:r "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" | Out-Null

Write-Host "Tarea '$TaskName' programada todos los dias a las $Hora -> $Destino (conserva $Dias dias)" -ForegroundColor Green
Write-Host "Probar ahora:  Start-ScheduledTask -TaskName '$TaskName'   y revisar $Destino\respaldo.log"
