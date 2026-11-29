$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Startup = [Environment]::GetFolderPath("Startup")
$VbsPath = Join-Path $Startup "GamingNews.vbs"

if (Get-ScheduledTask -TaskName "GamingNews-Watchdog" -ErrorAction SilentlyContinue) {
    throw "Boot task 'GamingNews-Watchdog' is installed. Use .\deploy\uninstall_startup_task.ps1 (as Administrator)."
}

Remove-Item $VbsPath -ErrorAction SilentlyContinue

Write-Host "Stopping processes..."
$StateDir = Join-Path $Root "state"
New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
$ShutdownFlag = Join-Path $StateDir "shutdown.flag"
Set-Content -Path $ShutdownFlag -Value "uninstall" -Encoding ASCII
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

Write-Host "Autostart removed."
