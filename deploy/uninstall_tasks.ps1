$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$SchedulerName = "GamingNews-Scheduler"
$BotName = "GamingNews-ModerationBot"

Write-Host "Останавливаю задачи..."
Stop-ScheduledTask -TaskName $SchedulerName -ErrorAction SilentlyContinue
Stop-ScheduledTask -TaskName $BotName -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2

Unregister-ScheduledTask `
    -TaskName $SchedulerName `
    -Confirm:$false `
    -ErrorAction SilentlyContinue
Unregister-ScheduledTask `
    -TaskName $BotName `
    -Confirm:$false `
    -ErrorAction SilentlyContinue

Remove-Item (Join-Path $Root "state\scheduler.lock") -ErrorAction SilentlyContinue
Remove-Item (Join-Path $Root "state\moderation_bot.lock") -ErrorAction SilentlyContinue

Write-Host "Задачи удалены."
