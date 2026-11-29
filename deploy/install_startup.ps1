param(
    [switch]$Live
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Pythonw = Join-Path $Root ".venv\Scripts\pythonw.exe"

$BootTask = Get-ScheduledTask -TaskName "GamingNews-Watchdog" -ErrorAction SilentlyContinue
if ($BootTask) {
    throw "Boot task 'GamingNews-Watchdog' is installed. Use .\deploy\restart_service.ps1 [-Live|-Dry] for mode changes, or .\deploy\uninstall_startup_task.ps1 to remove it."
}

if (-not (Test-Path $Pythonw)) {
    throw "pythonw.exe not found: $Pythonw. Create venv and install dependencies."
}

Write-Host "Stopping old processes..."
$StateDir = Join-Path $Root "state"
New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
$ShutdownFlag = Join-Path $StateDir "shutdown.flag"
Set-Content -Path $ShutdownFlag -Value "install" -Encoding ASCII
$deadline = (Get-Date).AddSeconds(30)
do {
    Start-Sleep -Seconds 1
    $alive = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
        Where-Object { $_.CommandLine -like "*$Root*" }
} while ($alive -and (Get-Date) -lt $deadline)
Remove-Item $ShutdownFlag -ErrorAction SilentlyContinue
for ($i = 0; $i -lt 5; $i++) {
    $alive = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
        Where-Object { $_.CommandLine -like "*$Root*" }
    if (-not $alive) { break }
    $alive | ForEach-Object {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 2
}
Start-Sleep -Seconds 2

Remove-Item (Join-Path $Root "state\scheduler.lock") -ErrorAction SilentlyContinue
Remove-Item (Join-Path $Root "state\moderation_bot.lock") -ErrorAction SilentlyContinue
Remove-Item (Join-Path $Root "state\watchdog.lock") -ErrorAction SilentlyContinue

$StateDir = Join-Path $Root "state"
New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
$Mode = if ($Live) { "live" } else { "dry" }
Set-Content -Path (Join-Path $StateDir "publish_mode.txt") -Value $Mode -Encoding ASCII

$Startup = [Environment]::GetFolderPath("Startup")
$VbsPath = Join-Path $Startup "GamingNews.vbs"
$Lines = @(
    'Set shell = CreateObject("WScript.Shell")',
    ('shell.CurrentDirectory = "' + $Root + '"'),
    'Dim q',
    'q = Chr(34)',
    ('shell.Run q & "' + $Pythonw + '" & q & " " & q & "' + $Root + '\deploy\watchdog.py" & q, 0, False')
)
Set-Content -Path $VbsPath -Value $Lines -Encoding ASCII

Start-Process -FilePath "wscript.exe" -ArgumentList "`"$VbsPath`""

Write-Host ""
Write-Host "Autostart installed: $VbsPath"
Write-Host "Mode: $Mode"
if (-not $Live) {
    Write-Host "Bot is in DRY-RUN. For real publishing: .\deploy\install_startup.ps1 -Live"
}
Write-Host "Status: .\deploy\status_startup.ps1"
Write-Host "Logs: logs\watchdog.log, logs\scheduler.log, logs\moderation.log"
