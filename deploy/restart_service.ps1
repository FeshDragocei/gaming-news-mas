# Restarts the Gaming News boot task gracefully (state is saved, backups are made).
# Optional mode switch: -Live or -Dry.
#
#   .\deploy\restart_service.ps1
#   .\deploy\restart_service.ps1 -Live
#   .\deploy\restart_service.ps1 -Dry
#
# ASCII-only: Windows PowerShell 5.1 reads .ps1 without BOM as ANSI.
param(
    [switch]$Live,
    [switch]$Dry
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$StateDir = Join-Path $Root "state"
$ShutdownFlag = Join-Path $StateDir "shutdown.flag"
$TaskName = "GamingNews-Watchdog"
$ModeFile = Join-Path $StateDir "publish_mode.txt"

if ($Live -and $Dry) { throw "Use either -Live or -Dry, not both." }

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if (-not $task) {
    throw "Task $TaskName is not installed. Run deploy\install_startup_task.ps1 as Administrator."
}

if ($Live) {
    Set-Content -Path $ModeFile -Value "live" -Encoding ASCII
    Write-Host "Mode: live"
}
if ($Dry) {
    Set-Content -Path $ModeFile -Value "dry" -Encoding ASCII
    Write-Host "Mode: dry"
}

New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
Set-Content -Path $ShutdownFlag -Value "restart" -Encoding ASCII
Write-Host "Waiting for graceful stop (up to 90s)..."

$deadline = (Get-Date).AddSeconds(90)
$state = (Get-ScheduledTask -TaskName $TaskName).State
while ($state -eq "Running" -and (Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 2
    $state = (Get-ScheduledTask -TaskName $TaskName).State
}

if ($state -eq "Running") {
    Write-Host "Graceful stop timed out, stopping the task..."
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 3
    $state = (Get-ScheduledTask -TaskName $TaskName).State
}

if ($state -eq "Running") {
    Write-Host "Could not stop the task. Run this script as Administrator."
    exit 1
}

Remove-Item (Join-Path $StateDir "scheduler.lock") -ErrorAction SilentlyContinue
Remove-Item (Join-Path $StateDir "moderation_bot.lock") -ErrorAction SilentlyContinue
Remove-Item (Join-Path $StateDir "watchdog.lock") -ErrorAction SilentlyContinue
Remove-Item $ShutdownFlag -ErrorAction SilentlyContinue

Write-Host "Starting task..."
Start-ScheduledTask -TaskName $TaskName

$healthy = $false
$deadline = (Get-Date).AddSeconds(75)
do {
    Start-Sleep -Seconds 2
    try {
        $status = Invoke-RestMethod -Uri "http://127.0.0.1:8099/healthz" -TimeoutSec 3
        if ($status.ok) { $healthy = $true }
    } catch { }
} while (-not $healthy -and (Get-Date) -lt $deadline)

$state = (Get-ScheduledTask -TaskName $TaskName).State
Write-Host "Task state: $state; healthz ok: $healthy"
if (-not $healthy) {
    Write-Host "Check: .\deploy\status_startup.ps1"
    exit 1
}
