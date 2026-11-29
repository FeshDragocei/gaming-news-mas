# Registers the Gaming News watchdog as a Scheduled Task that starts at boot,
# before any user logs in (S4U logon: no password is stored).
# Run as Administrator:
#   .\deploy\install_startup_task.ps1
#   .\deploy\install_startup_task.ps1 -RegisterOnly
# ASCII-only on purpose: Windows PowerShell 5.1 reads .ps1 without BOM as ANSI.
param(
    [switch]$RegisterOnly
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Pythonw = Join-Path $Root ".venv\Scripts\pythonw.exe"
$Watchdog = Join-Path $Root "deploy\watchdog.py"
$TaskName = "GamingNews-Watchdog"

if (-not (Test-Path $Pythonw)) {
    throw "pythonw.exe not found: $Pythonw. Create .venv and install requirements first."
}
if (-not (Test-Path $Watchdog)) {
    throw "watchdog.py not found: $Watchdog"
}

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principalCheck = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principalCheck.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Run this script as Administrator."
}

$userId = "$env:USERDOMAIN\$env:USERNAME"
Write-Host "Task user: $userId (S4U, no stored password)"

$action = New-ScheduledTaskAction `
    -Execute $Pythonw `
    -Argument "`"$Watchdog`"" `
    -WorkingDirectory $Root

$trigger = New-ScheduledTaskTrigger -AtStartup
try { $trigger.Delay = "PT30S" } catch { }

$principal = New-ScheduledTaskPrincipal `
    -UserId $userId `
    -LogonType S4U `
    -RunLevel Highest

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Principal $principal `
    -Settings $settings `
    -Description "Gaming News: watchdog (scheduler, moderation bot, healthcheck)" `
    -Force | Out-Null

Write-Host "Task registered: $TaskName"

if ($RegisterOnly) {
    $task = Get-ScheduledTask -TaskName $TaskName
    Write-Host "Register-only mode: task is $($task.State), not started."
    exit 0
}

Write-Host "Starting now..."

Remove-Item (Join-Path $Root "state\watchdog.lock") -ErrorAction SilentlyContinue
Start-ScheduledTask -TaskName $TaskName

$deadline = (Get-Date).AddSeconds(75)
$healthy = $false
do {
    Start-Sleep -Seconds 2
    try {
        $status = Invoke-RestMethod -Uri "http://127.0.0.1:8099/healthz" -TimeoutSec 3
        if ($status.ok) { $healthy = $true }
    } catch { }
} while (-not $healthy -and (Get-Date) -lt $deadline)

$task = Get-ScheduledTask -TaskName $TaskName
$info = Get-ScheduledTaskInfo -TaskName $TaskName
$processes = @(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -like "*$Root*" })

Write-Host ""
Write-Host "State:        $($task.State)"
Write-Host "Last result:  $($info.LastTaskResult)"
Write-Host "pythonw:      $($processes.Count) (venv pairs: 4 logical processes = 8)"
Write-Host "healthz ok:   $healthy"
if (-not $healthy) {
    Write-Host ""
    Write-Host "healthz is not ready yet. Check:"
    Write-Host "  .\deploy\status_startup.ps1"
    Write-Host "  Get-ScheduledTaskInfo -TaskName $TaskName"
    exit 1
}
