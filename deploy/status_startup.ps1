$Root = Split-Path -Parent $PSScriptRoot
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Startup = [Environment]::GetFolderPath("Startup")
$VbsPath = Join-Path $Startup "GamingNews.vbs"
$ModeFile = Join-Path $Root "state\publish_mode.txt"

Write-Host "== Autostart =="
if (Test-Path $VbsPath) {
    Write-Host "installed: $VbsPath"
} else {
    Write-Host "not installed"
}

Write-Host "== Boot task =="
$TaskName = "GamingNews-Watchdog"
$Task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($Task) {
    $Info = Get-ScheduledTaskInfo -TaskName $TaskName
    Write-Host "installed: state=$($Task.State) lastResult=$($Info.LastTaskResult) lastRun=$($Info.LastRunTime)"
} else {
    Write-Host "not installed"
}

Write-Host "== Mode =="
if (Test-Path $ModeFile) {
    Get-Content $ModeFile
} else {
    Write-Host "dry (default)"
}

Write-Host "== Heartbeats =="
Get-ChildItem (Join-Path $Root "state\heartbeat_*.json") -ErrorAction SilentlyContinue |
    ForEach-Object {
        Write-Host $_.Name
        Get-Content $_.FullName -Encoding UTF8
    }

Write-Host "== pythonw processes =="
$All = @(Get-Process pythonw -ErrorAction SilentlyContinue)
$Visible = @($All | Where-Object { $_.Path -like "$Root\.venv\*" })
if ($Visible.Count -gt 0) {
    $Visible | Select-Object Id, SessionId, Path | Format-Table -AutoSize
    Write-Host "count: $($Visible.Count)"
} elseif ($All.Count -gt 0) {
    $All | Select-Object Id, SessionId | Format-Table -AutoSize
    Write-Host "count: $($All.Count) (details hidden for session 0; expected 8 = 4 logical)"
} else {
    Write-Host "none"
}

Write-Host "== healthz =="
try {
    $Status = Invoke-RestMethod -Uri "http://127.0.0.1:8099/healthz" -TimeoutSec 3
    Write-Host "ok=$($Status.ok)"
    $Status.components.PSObject.Properties | ForEach-Object {
        Write-Host ("  {0}: status={1} age={2}s" -f $_.Name, $_.Value.status, $_.Value.age_seconds)
    }
} catch {
    Write-Host "not reachable: $($_.Exception.Message)"
}

Write-Host "== watchdog.log =="
Get-Content (Join-Path $Root "logs\watchdog.log") -Encoding UTF8 -Tail 8 -ErrorAction SilentlyContinue

Write-Host "== scheduler.log =="
Get-Content (Join-Path $Root "logs\scheduler.log") -Encoding UTF8 -Tail 5 -ErrorAction SilentlyContinue

Write-Host "== moderation.log =="
Get-Content (Join-Path $Root "logs\moderation.log") -Encoding UTF8 -Tail 5 -ErrorAction SilentlyContinue
