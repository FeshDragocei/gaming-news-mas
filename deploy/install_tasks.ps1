param(
    [switch]$Live
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Pythonw = Join-Path $Root ".venv\Scripts\pythonw.exe"

if (Get-ScheduledTask -TaskName "GamingNews-Watchdog" -ErrorAction SilentlyContinue) {
    throw "Boot task 'GamingNews-Watchdog' is installed. Remove it first: .\deploy\uninstall_startup_task.ps1"
}

if (-not (Test-Path $Pythonw)) {
    throw "Не найден pythonw.exe: $Pythonw. Создай venv и установи зависимости."
}

$SchedulerName = "GamingNews-Scheduler"
$BotName = "GamingNews-ModerationBot"

$SchedulerArgs = "scripts\run_scheduler.py --interval 30"
$BotArgs = if ($Live) {
    "scripts\run_moderation_bot.py --auto"
} else {
    "scripts\run_moderation_bot.py --auto --dry-run"
}

Write-Host "Останавливаю старые задачи..."
Stop-ScheduledTask -TaskName $SchedulerName -ErrorAction SilentlyContinue
Stop-ScheduledTask -TaskName $BotName -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
Remove-Item (Join-Path $Root "state\scheduler.lock") -ErrorAction SilentlyContinue
Remove-Item (Join-Path $Root "state\moderation_bot.lock") -ErrorAction SilentlyContinue

$Trigger = New-ScheduledTaskTrigger -AtLogOn
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -MultipleInstances IgnoreNew

$SchedulerAction = New-ScheduledTaskAction `
    -Execute $Pythonw `
    -Argument $SchedulerArgs `
    -WorkingDirectory $Root
$BotAction = New-ScheduledTaskAction `
    -Execute $Pythonw `
    -Argument $BotArgs `
    -WorkingDirectory $Root

Register-ScheduledTask `
    -TaskName $SchedulerName `
    -Action $SchedulerAction `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Gaming News: сбор новостей и очередь модерации" `
    -Force | Out-Null

Register-ScheduledTask `
    -TaskName $BotName `
    -Action $BotAction `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Gaming News: публикация по слотам" `
    -Force | Out-Null

Start-ScheduledTask -TaskName $SchedulerName
Start-ScheduledTask -TaskName $BotName

Write-Host ""
Write-Host "Задачи установлены и запущены."
Write-Host "  $SchedulerName -> $SchedulerArgs"
Write-Host "  $BotName       -> $BotArgs"
if (-not $Live) {
    Write-Host ""
    Write-Host "Бот работает в DRY-RUN: в канал ничего не публикуется."
    Write-Host "Для реальной публикации: .\deploy\install_tasks.ps1 -Live"
}
Write-Host ""
Write-Host "Статус: .\deploy\status_tasks.ps1"
Write-Host "Логи: logs\scheduler.log, logs\moderation.log"
