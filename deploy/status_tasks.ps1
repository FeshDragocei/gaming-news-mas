$Root = Split-Path -Parent $PSScriptRoot

Write-Host "== Задачи =="
Get-ScheduledTask -TaskName "GamingNews-*" -ErrorAction SilentlyContinue |
    ForEach-Object {
        $info = $_ | Get-ScheduledTaskInfo
        [pscustomobject]@{
            Task = $_.TaskName
            State = $_.State
            LastRun = $info.LastRunTime
            LastResult = $info.LastTaskResult
            NextRun = $info.NextRunTime
        }
    } |
    Format-Table -AutoSize

Write-Host "== Процессы pythonw =="
Get-Process pythonw -ErrorAction SilentlyContinue |
    Select-Object Id, StartTime, Path |
    Format-Table -AutoSize

Write-Host "== scheduler.log (последние 5) =="
Get-Content (Join-Path $Root "logs\scheduler.log") -Encoding UTF8 -Tail 5 -ErrorAction SilentlyContinue

Write-Host "== moderation.log (последние 5) =="
Get-Content (Join-Path $Root "logs\moderation.log") -Encoding UTF8 -Tail 5 -ErrorAction SilentlyContinue
