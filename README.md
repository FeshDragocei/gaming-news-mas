# Gaming News MAS

Мультиагентная система для публикации игровых новостей в Telegram.

## Ростер

| Роль | Тип | Задача |
|---|---|---|
| Curator | LLM | Отбор 5–10 новостей из потока |
| Writer | LLM | Пересказ одной новости |
| Editor | LLM | Проверка и приёмка, цикл rewrite |
| Publisher | код | Расписание, картинка, отправка |
| Orchestrator | код | Очередь, гейты, ретраи |

## Структура

```
config/
  sources.yaml       # 18 RSS-источников
  style_guide.md     # голос канала
core/
  rss.py             # сбор кандидатов
  articles.py        # извлечение текста статьи
  images.py          # картинка: RSS -> og:image -> Steam -> Wikipedia
  state.py           # состояние между запусками
  orchestrator.py    # детерминированный пайплайн
  config.py          # настройки из .env
  telegram.py        # клиент Telegram Bot API
  media.py           # скачивание и ресайз картинок
  schedule.py        # окна публикации и интервалы
  publisher.py       # превью, модерация, публикация
  scheduler.py       # периодический сбор и постановка в очередь
  lock.py            # файловый лок
  queue.py           # персистентная очередь модерации
  moderation.py      # постоянный бот модерации
  usage.py           # учёт токенов и стоимости
  alerts.py          # алерты в Telegram
  backup.py          # бэкапы state/
  health.py          # heartbeat и healthcheck
  shutdown.py        # graceful shutdown
harness/
  curator.md         # промпт Curator
  curator_schema.py
  curator.py
  writer.md          # промпт Writer
  writer_schema.py
  writer.py
  editor.md          # промпт Editor
  editor_schema.py
  editor.py
tests/
  test_curator.py
  test_writer.py
  test_editor.py
  test_images.py
  test_articles.py
  test_state.py
  test_orchestrator.py
  test_telegram.py
  test_media.py
  test_schedule.py
  test_publisher.py
  test_scheduler.py
  test_queue.py
  test_moderation.py
  test_usage.py
  test_alerts.py
  test_backup.py
  test_health.py
  test_shutdown.py
scripts/
  smoke_curator.py
  smoke_writer.py
  smoke_editor.py
  smoke_images.py
  smoke_orchestrator.py
  smoke_publisher.py
  run_scheduler.py
  run_moderation_bot.py
  make_placeholder.py
  health_server.py
  backup_state.py
  usage_report.py
  stop_gracefully.py
```

## Быстрый старт

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pytest -q
```

Живые прогоны требуют `OPENROUTER_API_KEY` в `.env`.

## Картинки

Каждый пост выходит с изображением. Приоритет: картинка из RSS → `og:image` статьи → обложка игры через Steam API → Wikipedia → заглушка канала.

## Публикация и модерация

Два процесса:

1. **Планировщик** собирает новости и кладёт одобренные Editor посты в `state/moderation_queue.json`.
2. **Бот модерации** — единственный поллер Telegram: отправляет превью, обрабатывает кнопки и ответы, публикует.

Превью с кнопками «Опубликовать / Переписать / Пропустить». Переписывание — ответом на сообщение с постом. Публикация только после аппрува и в разрешённые часы.

После аппрува пост **не уходит сразу**: бот ставит его в следующий свободный слот. По умолчанию — каждые 75 минут в окне 9–21, максимум 10 постов в день. Когда слот наступает, бот публикует пост. Если слот занят или лимит исчерпан, пост переносится дальше.

Проверка без публикации в канал:

```powershell
.venv\Scripts\python.exe scripts\run_scheduler.py --once --ignore-schedule --max-posts 1
.venv\Scripts\python.exe scripts\run_moderation_bot.py --dry-run
```

Быстрый тест расписания (слот через 1 минуту):

```powershell
.venv\Scripts\python.exe scripts\run_moderation_bot.py --once --dry-run --ignore-schedule --post-interval 1
```

Постоянный запуск:

```powershell
.venv\Scripts\python.exe scripts\run_scheduler.py --interval 30
.venv\Scripts\python.exe scripts\run_moderation_bot.py
```

### Автономный режим

Editor остаётся финальным гейтом. Если пост одобрен, бот сам ставит его в следующий слот и публикует — без кнопок и без твоего участия.

```powershell
.venv\Scripts\python.exe scripts\run_moderation_bot.py --auto
```

Или включи в `.env`:

```
AUTO_PUBLISH=true
```

В авто-режиме в чат приходят только уведомления «Автопубликация» и «Опубликовано». Ручной режим остаётся по умолчанию.

Проверка без публикации в канал:

```powershell
.venv\Scripts\python.exe scripts\run_moderation_bot.py --auto --dry-run --ignore-schedule --post-interval 1
```

Файлы состояния: `state/moderation_queue.json`, `state/moderation_offset.json`.
Локи: `state/scheduler.lock`, `state/moderation_bot.lock`.
Логи: `logs/scheduler.log`, `logs/moderation.log`.

## Мониторинг и надёжность

### Алерты

Планировщик и бот пишут алерты в Telegram при падении пайплайна или серии ошибок. Порог и cooldown задаются в `.env`:

```
ALERT_THRESHOLD=3
ALERT_COOLDOWN_MINUTES=10
ALERT_CHAT_ID=          # по умолчанию чат модератора
```

Состояние алертов: `state/alerts_scheduler.json`, `state/alerts_moderation.json`.

### Бэкапы state

Каждые 60 минут и при остановке создаётся копия `state/` в `backups/state_YYYYMMDD_HHMMSS/`. Хранятся последние 10 копий.

```
BACKUP_INTERVAL_MINUTES=60
BACKUP_KEEP=10
```

Ручной бэкап:

```powershell
.venv\Scripts\python.exe scripts\backup_state.py
```

### Graceful shutdown

Остановка через файл-флаг, а не убийство процесса:

```powershell
.venv\Scripts\python.exe scripts\stop_gracefully.py
```

Watchdog увидит `state/shutdown.flag`, даст процессам до 30 секунд, затем завершит оставшиеся. При остановке дописываются state, очередь и offset, создаётся бэкап.

### Heartbeat и healthcheck

Каждый цикл планировщик и бот обновляют:

```
state/heartbeat_scheduler.json
state/heartbeat_moderation.json
```

Проверка через HTTP:

```powershell
.venv\Scripts\python.exe scripts\health_server.py --port 8080
```

`GET /healthz` вернёт `200`, если все heartbeat свежие, и `503`, если компонент упал или устарел.

Внешний бесплатный монитор: создай чек в healthchecks.io и укажи URL в `.env`:

```
HEALTHCHECK_URL=https://hc-ping.com/xxxx
```

Планировщик и бот будут пинговать его каждый цикл.

### Учёт токенов

Каждый вызов модели пишется в `state/usage.jsonl` с ценой. Отчёт за сутки:

```powershell
.venv\Scripts\python.exe scripts\usage_report.py
```

Цены задаются в `config/prices.json` (если файла нет — используются встроенные).

## Деплой

Windows, задача при загрузке (работает до входа в систему):

```powershell
.\deploy\install_startup_task.ps1    # один раз, нужен админ/UAC
.\deploy\status_startup.ps1
.\deploy\restart_service.ps1 -Live   # переключить в live
.\deploy\uninstall_startup_task.ps1  # остановить и снять
```

Fallback: автозапуск после входа пользователя:

```powershell
.\deploy\install_startup.ps1 -Live
.\deploy\uninstall_startup.ps1
```

Linux/VPS, 24/7 через systemd:

```powershell
.\deploy\vps\package.ps1 -IncludeState   # собрать zip
```

```bash
scp gaming-news-mas-vps.zip ubuntu@SERVER:~/gnm.zip
ssh ubuntu@SERVER
unzip -q gnm.zip -d ~/gaming-news-mas && cd ~/gaming-news-mas
bash deploy/vps/install.sh
```

Подробности: `deploy/README.md` и `deploy/vps/README.md`.

GitHub Actions (без своего ПК, публичный репозиторий, запуск каждые 45 минут):

```powershell
git remote add origin https://github.com/ЛОГИН/gaming-news-mas.git
git push -u origin main
```

Дальше — секреты в GitHub, `CI_DRY_RUN=1`, первый dry-run. Полная инструкция:
`deploy/github/README.md`. Публикует только один источник: перед включением live
Windows-версию нужно остановить.

## Статус

- [x] Curator harness
- [x] Writer harness
- [x] Editor harness
- [x] Orchestrator
- [x] Publisher
- [x] Telegram-модерация (превью + кнопки)
- [x] Очередь модерации
- [x] Постоянный бот модерации
- [x] Автозапуск по расписанию
- [x] Расписание по слотам (75 мин, 10 постов/день)
- [x] Автономная публикация без аппрува
- [x] Деплой 24/7 (задача при загрузке + watchdog)
- [x] Алерты в Telegram
- [x] Бэкапы state
- [x] Graceful shutdown
- [x] Учёт токенов и стоимости
- [x] Heartbeat и healthcheck
- [ ] Боевая публикация в канал
