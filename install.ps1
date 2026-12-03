# KERNEL+ Nexus v1 — Windows install (operator host)
# Creates the KERNEL-Nexus-Gateway scheduled task (AtLogOn) that starts the
# loopback-only gateway. Fail-closed: refuses to run without Python and
# without KERNEL_NEXUS_TOKEN set. Never generates, prints, or stores a token.
# Zero spend: uses only the local machine and the existing Python install.
# Run once from the repo root in PowerShell:  .\install.ps1

$ErrorActionPreference = 'Stop'

$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { throw 'Python is not on PATH. Install the existing local Python first; this script installs nothing.' }

if (-not $env:KERNEL_NEXUS_TOKEN -or $env:KERNEL_NEXUS_TOKEN.Length -lt 32) {
    throw 'KERNEL_NEXUS_TOKEN is not set (or too short) in this session. Set it first with setx (new terminal afterwards), e.g.: setx KERNEL_NEXUS_TOKEN "<token generated locally>". The token is never printed or stored by this script.'
}

$gatewayDir = Join-Path $PSScriptRoot 'gateway'
$gatewayPy = Join-Path $gatewayDir 'nexus_gateway.py'
if (!(Test-Path $gatewayPy)) { throw "Gateway not found at $gatewayPy. Run this script from the repo root." }

$taskName = 'KERNEL-Nexus-Gateway'
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing) {
    Write-Host "Scheduled task '$taskName' already exists (state: $($existing.State)). Nothing changed."
    Write-Host 'To update it, remove it first: Unregister-ScheduledTask -TaskName KERNEL-Nexus-Gateway'
    exit 0
}

$action = New-ScheduledTaskAction -Execute 'python' `
    -Argument "nexus_gateway.py --port 8768 --db ./.local/nexus.sqlite3" `
    -WorkingDirectory $gatewayDir
$trigger = New-ScheduledTaskTrigger -AtLogOn
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger `
    -Principal $principal -Settings $settings `
    -Description 'KERNEL+ Nexus v1 local dispatch gateway (loopback 127.0.0.1:8768, ZERO_SPEND).' | Out-Null

Write-Host "Created scheduled task '$taskName' (AtLogOn, as $env:USERNAME)."
Write-Host 'Start it now with:  Start-ScheduledTask -TaskName KERNEL-Nexus-Gateway'
Write-Host 'Check health with:  $h = @{ Authorization = "Bearer $env:KERNEL_NEXUS_TOKEN" }; Invoke-RestMethod http://127.0.0.1:8768/api/v1/health -Headers $h'
Write-Host 'Resting state: status local-ready, dispatchAuthorized false, blockers [NO_READY_JOB].'
