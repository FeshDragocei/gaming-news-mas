# Деплой на Windows

Для Linux/VPS (24/7, systemd) — отдельный комплект: `deploy/vps/README.md`.

## Вариант 1: задача при загрузке (рекомендуется)

Задача `GamingNews-Watchdog` стартует **до входа пользователя**, поэтому переживает
перезагрузку, обновление Windows и сбой питания. Пароль нигде не хранится (тип входа S4U).

Установка (один раз, нужен администратор — Windows покажет UAC):

```powershell
.\deploy\install_startup_task.ps1
```

Управление:

```powershell
.\deploy\status_startup.ps1              # статус, heartbeat, healthz, логи
.\deploy\restart_service.ps1             # мягкий рестарт (после обновления кода)
.\deploy\restart_service.ps1 -Live       # переключить в live и перезапустить
.\deploy\restart_service.ps1 -Dry        # переключить в dry и перезапустить
.\deploy\uninstall_startup_task.ps1      # остановить и снять задачу (админ)
```

Что создаётся:

- задача `GamingNews-Watchdog`: триггер «при запуске» + задержка 30 с;
- пользователь `FeshD`, `S4U`, `RunLevel Highest`;
- автоперезапуск при падении: 999 раз, интервал 1 минута, лимит времени снят.

Watchdog запускает:

| Процесс | Что делает |
|---|---|
| `run_scheduler.py --interval 30` | Сбор новостей и очередь |
| `run_moderation_bot.py --auto` | Слоты и публикация |
| `health_server.py --port 8099` | HTTP healthcheck |

В dry-режиме к боту добавляется `--dry-run` (режим берётся из `state/publish_mode.txt`).

**Особенность:** задача работает в сессии 0, поэтому Windows скрывает `CommandLine`
и `Path` её процессов. `status_startup.ps1` показывает количество `pythonw`
(8 = 4 логических процесса: watchdog, scheduler, bot, health), а остановка идёт
через файл-флаг и `Stop-ScheduledTask`, а не через перебор процессов.

## Вариант 2: Startup после входа (fallback)

Проще, но запускается **только после входа пользователя** — после перезагрузки без логина
бот молчит. Подходит, если ПК всегда разблокирован, или как запасной способ.

```powershell
.\deploy\install_startup.ps1          # dry-run
.\deploy\install_startup.ps1 -Live    # реальная публикация
.\deploy\status_startup.ps1
.\deploy\uninstall_startup.ps1
```

Создаёт `GamingNews.vbs` в папке Startup пользователя. При установленной задаче
из варианта 1 скрипты намеренно отказываются работать, чтобы не поднять второй watchdog.

## Вариант 3: Task Scheduler с двумя задачами (нужен администратор)

```powershell
.\deploy\install_tasks.ps1
.\deploy\install_tasks.ps1 -Live
.\deploy\status_tasks.ps1
.\deploy\uninstall_tasks.ps1
```

Триггер «при входе пользователя», без watchdog и health-сервера. Не смешивать с вариантом 1.

Если `Register-ScheduledTask` возвращает `Access denied` — запусти PowerShell от администратора.

## Мониторинг и остановка

- Heartbeat: `state/heartbeat_scheduler.json`, `state/heartbeat_moderation.json`.
- HTTP-проверка: `GET http://127.0.0.1:8099/healthz` (200 — всё живо, 503 — нет).
  Планировщик обновляет heartbeat каждые 30 секунд, в том числе во время ожидания цикла.
- Внешний монитор: `HEALTHCHECK_URL` в `.env` (healthchecks.io и аналоги).
- Бэкапы: `backups/`, раз в 60 минут и при остановке.
- Graceful stop: `python scripts/stop_gracefully.py` или `.\deploy\uninstall_startup_task.ps1`.
  Watchdog даёт процессам до 30 секунд на завершение, state и бэкап дописываются.

## Логи

```
logs\watchdog.log
logs\scheduler.log
logs\moderation.log
```

Ротация: 5 МБ, 3 архивных файла. При задаче S4U stdout скрыт, но файловые логи пишутся.

## Важно

- Вариант 1 работает без входа в систему; варианты 2 и 3 — только после логина.
- После первой перезагрузки проверь автозапуск:
  `Get-ScheduledTaskInfo -TaskName GamingNews-Watchdog` (время `LastRunTime` должно быть
  чуть позже загрузки Windows), затем `curl http://127.0.0.1:8099/healthz`.
- Пока работает постоянный бот, не запускай `run_moderation_bot.py --once`: Telegram вернёт 409,
  потому что `getUpdates` может опрашивать только один процесс.
- Перед `-Live` проверь `.env`: `TELEGRAM_CHAT_ID`, `TELEGRAM_MODERATOR_CHAT_ID`,
  `SCHEDULE_ALLOWED_HOURS`, `MAX_POSTS_PER_DAY`, `POST_INTERVAL_MINUTES`.
- Бот должен быть администратором канала с правом публикации.
- Суточный лимит и окно публикации ограничивают расход и количество постов.
