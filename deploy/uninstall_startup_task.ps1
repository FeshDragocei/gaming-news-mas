# Removes the boot-time Scheduled Task and stops the processes gracefully.
# Does not touch state/, backups/ or .env.
# Run as Administrator:
#   .\deploy\uninstall_startup_task.ps1
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$TaskName = "GamingNews-Watchdog"
$StateDir = Join-Path $Root "state"
$ShutdownFlag = Join-Path $StateDir "shutdown.flag"

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$check = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $check.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Run this script as Administrator."
}

# 1. Ask the watchdog to stop its children and exit.
New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
Set-Content -Path $ShutdownFlag -Value "uninstall" -Encoding ASCII
Write-Host "Waiting for graceful stop (up to 90s)..."

$deadline = (Get-Date).AddSeconds(90)
$up = $true
while ($up -and (Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 2
    try {
        $null = Invoke-RestMethod -Uri "http://127.0.0.1:8099/healthz" -TimeoutSec 1
        $up = $true
    } catch {
        $up = $false
    }
}

# 2. Stop the task instance (terminates the process tree if anything is left).
if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 3
}

# 3. Remove the task so it does not start at next boot.
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Write-Host "Task removed: $TaskName"

# 4. Last resort: kill leftover project processes (admin can read CommandLine).
$left = @(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -like "*$Root*" })
if ($left.Count -gt 0) {
    Write-Host "Forcing $($left.Count) leftover process(es)..."
    $left | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 2
}

Remove-Item $ShutdownFlag -ErrorAction SilentlyContinue
Remove-Item (Join-Path $StateDir "scheduler.lock") -ErrorAction SilentlyContinue
Remove-Item (Join-Path $StateDir "moderation_bot.lock") -ErrorAction SilentlyContinue
Remove-Item (Join-Path $StateDir "watchdog.lock") -ErrorAction SilentlyContinue

Write-Host "Stopped. state/, backups/ and .env are intact."
Write-Host "Login autostart as fallback: .\deploy\install_startup.ps1"
