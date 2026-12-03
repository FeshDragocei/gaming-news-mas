# Контекст проекта: Gaming News MAS

> Файл для передачи контекста в следующий чат. Актуален на 27.11.2026, 04:10 MSK.
> Проект: `C:\Users\FeshD\Documents\Default Project\gaming-news-mas`

---

## 1. Что это за проект

Автономная мультиагентная система для сбора и публикации игровых новостей в Telegram-канал.

**Ключевые требования от пользователя:**
- 5–10 постов в день, максимум 10.
- Один пост = одна новость, хорошо пересказанная, без воды, со ссылкой на источник в конце.
- Русский язык, нейтральная подача.
- Без эмодзи и хэштегов.
- Каждый пост с картинкой, связанной с новостью.
- Дешёвая система: сильная модель только там, где нужна тщательная работа.
- Источники: крупные русские и английские сайты, минимум 10. Reddit не берём.
- Автономная публикация без аппрува (режим `live` + `auto`).

---

## 2. Архитектура: 3 агента + код

**Решение: агент там, где нужно суждение. Всё остальное — код.**

| Компонент | Тип | Модель | Задача |
|---|---|---|---|
| **Curator** | LLM | `deepseek/deepseek-v4.1-flash-1017` | Из 40–60 кандидатов выбрать 5–10 достойных, вернуть `candidate_id` + ранг + категорию |
| **Writer** | LLM | `openai/gpt-4o-mini` | Написать пост по статье: заголовок + тело 350–900 символов |
| **Editor** | LLM | `anthropic/claude-sonnet-5.5` | Проверить факты, полноту, воду. Вернуть `approve` / `rewrite` + замечания |
| **Orchestrator** | код | — | Пайплайн, гейты, rewrite-цикл (макс. 2), state |
| **Publisher** | код | — | Расписание, картинка, отправка, ретраи |
| **Scheduler** | код | — | Периодический запуск, окна сбора, лок |
| **ModerationBot** | код | — | Очередь, слоты, автопубликация, кнопки |

**Поток:**
```
RSS (18 источников) → дедуп/фильтр (код) → Curator → очередь
  → Writer → Editor → [rewrite ≤2] → очередь модерации
  → Publisher (слоты 9–21, интервал 75 мин) → Telegram-канал
```

**Почему не больше агентов:** Hunter (сбор) — детерминированная работа, LLM там не нужен. Analyst растворён в Writer/Editor. Отдельный Fact-checker не нужен — Editor это делает.

---

## 3. Текущее состояние деплоя

**Режим: `live` + `auto` (автономная публикация без аппрува).**

Запущено через задачу Windows при загрузке + watchdog:
```
Task Scheduler "GamingNews-Watchdog" (S4U, до входа пользователя)
  → watchdog  → scheduler + moderation bot + health server
```

**Процессы (Windows venv даёт пары launcher + base interpreter):**
- watchdog: 1 логический
- scheduler: 1 логический
- moderation bot: 1 логический
- health server: 1 логический (порт 8099)

**Автозапуск:** задача `GamingNews-Watchdog` в Планировщике заданий:
- триггер «при запуске», задержка 30 с;
- пользователь `FeshD`, тип входа `S4U` — **пароль не хранится**;
- `RunLevel Highest`, `Restart=999/1 мин`, лимит времени снят;
- работает до логина, в сессии 0.

> **Не проверено:** реальная перезагрузка. Пользователь отложил проверку
> (27.11.2026, 04:45). Задача зарегистрирована и запускается вручную корректно,
> boot-триггер ещё не наблюдался. При первой перезагрузке сверить
> `LastRunTime` задачи с временем загрузки Windows и `GET /healthz`.

Старый вариант (`Startup\GamingNews.vbs`) удалён. Скрипты: `deploy/install_startup_task.ps1`
(нужен админ/UAC), `deploy/restart_service.ps1 [-Live|-Dry]`, `deploy/uninstall_startup_task.ps1`.

**Особенность сессии 0:** у процессов скрыты `CommandLine` и `Path`, поэтому
`status_startup.ps1` показывает количество `pythonw` (ожидается 8 = 4 логических),
а для остановки используется файл-флаг + `Stop-ScheduledTask`, не перебор командных строк.

### VPS-комплект (готов, развёртывание отложено)

> **Решение пользователя (27.11.2026):** VPS пока не заводим, работаем на ПК.
> Комплект оставлен готовым — вернуться, когда появится сервер.

`deploy/vps/` доведён до боевого состояния в этом чате:

- 3 systemd-сервиса: `gaming-news-scheduler`, `gaming-news-bot`, `gaming-news-health` (127.0.0.1:8099);
- у каждого сервиса свой `SHUTDOWN_FLAG` (`core/shutdown.py` читает env), поэтому рестарт одного не останавливает другой;
- `install.sh`: проверка Python 3.10+/venv, venv, зависимости, чистка чужих локов, preflight, установка unit'ов, ожидание `/healthz`;
- `uninstall.sh` (данные сохраняются), `package.ps1` (zip с LF-скриптами и без `.venv`/логов/локов);
- `scripts/preflight.py`: `.env`, tz, каталоги, RSS-источники, OpenRouter, `getMe`, доступ к каналу и права админа. Ничего не публикует;
- `deploy/vps/README.md` — runbook: выбор провайдера, загрузка, проверка, обновление, troubleshooting.

Осталось только получить сервер (SSH-доступ) и выполнить `bash deploy/vps/install.sh`.

### GitHub Actions (код готов, не включён)

- `scripts/ci_cycle.py` — один цикл: публикация + сбор + слоты, без постоянных процессов.
- `.github/workflows/publish-v2.yml` — cron каждые 45 минут, `concurrency`, коммит `state/` обратно в репозиторий.
- `.gitignore` изменён: `state/` отслеживается, `.env`, логи, бэкапы и лок-файлы — нет.
- Тесты: `tests/test_ci_cycle.py`, всего 132 passed.
- Локальный git-репозиторий создан, первый коммит `7ffa2f0`.
- Инструкция: `deploy/github/README.md`.
- Ограничения: только `auto`, без кнопок; задержка GitHub 5–15 минут; при переключении
  на live остановить ПК-версию и синхронизировать `state/`, иначе дубли.

**Heartbeat:**
- `state/heartbeat_scheduler.json` — статус `ok` / `skipped`
- `state/heartbeat_moderation.json` — статус `ok`
- `GET http://127.0.0.1:8099/healthz` → 200 если всё живо, 503 если нет

**State:**
- `state/pipeline_state.json` — published / approved / rejected / backlog
- `state/moderation_queue.json` — очередь постов
- `state/usage.jsonl` — расход токенов
- `state/alerts_*.json` — состояние алертов
- `state/publish_mode.txt` — `live` или `dry`

---

## 4. Что реализовано и проверено

### Агенты
- Curator: выбор из 60 кандидатов, валидация `candidate_id`, защита от выдуманных ссылок.
- Writer: русский нейтральный текст, guardrails на длину, эмодзи, хэштеги.
- Editor: сверка фактов с источником, `approve`/`rewrite`, калиброван на баланс.
- Rewrite-цикл: до 2 раз, потом на стол человеку.

### Инфраструктура
- `core/rss.py` — 18 источников, дедуп, картинки из RSS.
- `core/articles.py` — извлечение текста статьи.
- `core/images.py` — цепочка: RSS → `og:image` → Steam API → Wikipedia → заглушка.
- `core/media.py` — скачивание, ресайз, сжатие.
- `core/state.py` — дедуп по URL, TTL для отклонённых и бэклога.
- `core/orchestrator.py` — полный пайплайн, изоляция ошибок.
- `core/queue.py` — очередь модерации с локами.
- `core/publisher.py` — превью, кнопки, аппрув, публикация.
- `core/schedule.py` — окна, интервалы, лимит в день.
- `core/scheduler.py` — периодический запуск, алерты, heartbeat, бэкап.
- `core/moderation.py` — постоянный бот, авто-режим, слоты.

### Надёжность и мониторинг (добавлено в этом чате)
1. **Алерты в Telegram** — `core/alerts.py`. Порог ошибок, cooldown, состояние в `state/alerts_*.json`. Проверено: тестовый алерт дошёл.
2. **Бэкап state** — `core/backup.py`. Раз в час + при остановке, ротация 7 копий. Проверено: 7 бэкапов, бэкап при shutdown.
3. **Graceful shutdown** — `core/shutdown.py` + флаг `state/shutdown.flag`. Watchdog ловит, останавливает, state сохраняется. Проверено.
4. **Учёт стоимости** — `core/usage.py`. Каждый вызов пишет в `state/usage.jsonl`. `scripts/usage_report.py` для отчёта. Проверено: 10 вызовов, $0.0645 за прогон.
5. **Healthcheck** — `core/health.py` + `scripts/health_server.py`. Heartbeat-файлы + HTTP-эндпоинт. Проверено: HTTP 200, ok=True.

### Тесты
**126 passed** (без сети). Покрыты все модули, включая новые.

---

## 5. Исправленные проблемы в этом чате

1. Дублирующиеся вызовы `record_response` в `curator.py`, `writer.py`, `editor.py` — убраны.
2. Writer падал на теле 907 символов при лимите 800 — поднят до 900.
3. Editor обрезался в пустой JSON — `max_tokens` 2500 → 4000, добавлен retry.
4. Дублирующие процессы watchdog — добавлен файловый лок `state/watchdog.lock`.
5. Health-сервер добавлен в watchdog третьим процессом.
6. Ложный `503` каждые 30 минут: планировщик бил heartbeat только в конце цикла,
   а health-сервер ждёт свежесть 10 минут. Теперь `_sleep_with_heartbeat` пишет
   heartbeat каждые 30 с (`phase: waiting`), добавлен тест. Проверено в бою: `ok=True`.
7. Автозапуск не переживал перезагрузку: папка Startup срабатывает только после
   входа пользователя. Сделан задача `GamingNews-Watchdog` (при загрузке, S4U,
   без пароля). Проверено запуском: 4 логических процесса, `healthz` ok.
6. `install_startup.ps1` и `uninstall_startup.ps1` — более агрессивная остановка процессов, чистка `watchdog.lock`.

---

## 6. Известные ограничения и незакрытые задачи

### Блокеры
1. **ПК должен быть включён.** Все механизмы работают, только пока машина работает. VPS-комплект готов (`deploy/vps/`), но пользователь решил пока остаться на ПК — 24/7 зависит от питания, сна и входа пользователя.
2. **Токен бота менялся.** Пользователь сделал `/revoke` в `@BotFather` и обновил `.env`. Текущий бот: `@Publikyubot`, id `9192206573`.

### Незакрытые задачи
1. **VPS-деплой** — комплект в `deploy/vps/` доделан и проверен локально (preflight, сборка zip, 125 тестов), осталось развернуть на сервере. Нужен бесплатный/дешёвый VPS.
2. **Разнос постов по дню** — сейчас публикация идёт по слотам, но проверить 5–10 постов в день на живом трафике ещё нужно.
3. **Качество отбора** — Curator и Editor стоит тюнить по живым примерам (пока калибровка базовая).
4. **Кросс-языковой дедуп** — одна новость на EN и RU сайтах может попасть дважды.
5. **Бэклог** — сейчас заменяется бэклогом текущего Curator'а, старые кандидаты могут теряться.

### Риски
- **OpenRouter 403** — был один транзиентный 403 на прогоне. Мониторить.
- **Telegram API** — был транзиентный сбой соединения. Ретраи есть.
- **Стоимость** — Editor на `claude-sonnet-5.5` даёт ~$0.06 за прогон. При 10 постах/день ~$6–7/мес. Можно снизить, если заменить Editor на `deepseek-v4-pro` (~$1.2/мес).

---

## 7. Ключевые файлы

```
core/
  config.py        # настройки из .env
  rss.py           # сбор кандидатов
  articles.py      # текст статьи
  images.py        # цепочка картинок
  media.py         # скачивание/ресайз
  state.py         # дедуп, TTL, бэклог
  orchestrator.py  # пайплайн
  queue.py         # очередь модерации
  publisher.py     # превью, аппрув, публикация
  schedule.py      # окна, слоты, лимиты
  scheduler.py     # периодический запуск + алерты + heartbeat + бэкап
  moderation.py    # постоянный бот + авто-режим
  telegram.py      # Bot API
  alerts.py        # алерты
  backup.py        # бэкап state
  health.py        # heartbeat
  shutdown.py      # graceful shutdown
  usage.py         # учёт токенов
  lock.py          # файловые локи
harness/
  curator.py/.md/.schema.py
  writer.py/.md/.schema.py
  editor.py/.md/.schema.py
scripts/
  run_scheduler.py       # запуск планировщика
  run_moderation_bot.py  # запуск бота
  health_server.py       # HTTP healthcheck
  usage_report.py        # отчёт по расходам
  backup_state.py        # ручной бэкап
  stop_gracefully.py     # мягкая остановка (--component для VPS)
  preflight.py           # проверка готовности к live
  ci_cycle.py            # один цикл для GitHub Actions
  publish_now.py         # публикация поста вручную
  smoke_*.py             # живые проверки
.github/
  workflows/publish-v2.yml  # cron 45 мин + коммит state
deploy/
  github/README.md         # подробная инструкция по GitHub Actions
  install_startup_task.ps1   # задача при загрузке S4U — основной автозапуск
  restart_service.ps1        # мягкий рестарт, -Live / -Dry
  uninstall_startup_task.ps1 # снять задачу
  status_startup.ps1         # статус: задача, heartbeat, healthz, логи
  install_startup.ps1        # fallback: Startup после входа (dry/live)
  uninstall_startup.ps1      # fallback: удалить Startup
  watchdog.py                # супервизор процессов
  vps/                       # комплект для Linux
    install.sh               # venv + preflight + 3 systemd-сервиса
    uninstall.sh             # снять сервисы (state сохраняется)
    package.ps1              # zip для загрузки на сервер
    gaming-news-*.service
    README.md                # runbook деплоя
config/
  sources.yaml     # 18 RSS-источников
  style_guide.md   # стиль канала
  prices.json      # цены моделей
```

---

## 8. Команды для работы

```powershell
cd "C:\Users\FeshD\Documents\Default Project\gaming-news-mas"

# Статус (задача, heartbeat, healthz, логи)
.\deploy\status_startup.ps1

# Переключить в live / dry (мягкий рестарт)
.\deploy\restart_service.ps1 -Live
.\deploy\restart_service.ps1 -Dry

# Перезапустить после обновления кода
.\deploy\restart_service.ps1

# Установить задачу при загрузке (нужен админ/UAC)
.\deploy\install_startup_task.ps1

# Остановить всё и снять задачу (нужен админ)
.\deploy\uninstall_startup_task.ps1

# Fallback: автозапуск после входа пользователя
.\deploy\install_startup.ps1 -Live
.\deploy\uninstall_startup.ps1

# Мягкая остановка (сохраняет state)
.venv\Scripts\python.exe scripts\stop_gracefully.py

# Отчёт по расходам
.venv\Scripts\python.exe scripts\usage_report.py

# Healthcheck
.venv\Scripts\python.exe -c "import httpx; print(httpx.get('http://127.0.0.1:8099/healthz').text)"

# Тесты
.venv\Scripts\python.exe -m pytest -q

# Один цикл пайплайна (dry, без публикации)
.venv\Scripts\python.exe scripts\run_scheduler.py --once --ignore-schedule
```

### VPS

```powershell
# собрать zip (с историей state/)
.\deploy\vps\package.ps1 -IncludeState

# загрузить и поставить
scp .\gaming-news-mas-vps.zip ubuntu@SERVER:~/gnm.zip
```

```bash
# на сервере
unzip -q ~/gnm.zip -d ~/gaming-news-mas && cd ~/gaming-news-mas
bash deploy/vps/install.sh
systemctl status gaming-news-scheduler gaming-news-bot gaming-news-health
curl -s http://127.0.0.1:8099/healthz
```

---

## 9. Настройки `.env`

```env
OPENROUTER_API_KEY=...
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHAT_ID=...              # канал
TELEGRAM_MODERATOR_CHAT_ID=...    # приватный чат модерации
ALERT_CHAT_ID=...                 # опционально, отдельный чат алертов
TIMEZONE=Europe/Moscow
SCHEDULE_ALLOWED_HOURS=9-21
MIN_INTERVAL_MINUTES=15
MAX_POSTS_PER_DAY=10
POST_INTERVAL_MINUTES=75
AUTO_PUBLISH=true
APPROVAL_TIMEOUT_SECONDS=900
ALERT_THRESHOLD=3
ALERT_COOLDOWN_MINUTES=60
BACKUP_INTERVAL_MINUTES=60
BACKUP_KEEP=7
HEALTHCHECK_URL=                  # опционально, healthchecks.io
```

---

## 10. Что делать в следующем чате

**Приоритет 1 — включить GitHub Actions (код готов).**
Пользователь выбрал этот путь вместо VPS: публичный репозиторий, запуск каждые 45 минут.
Код и workflow готовы, локальный git-коммит `7ffa2f0` есть. Осталось:
создать публичный репозиторий, `git push`, добавить секреты, `CI_DRY_RUN=1`,
прогнать dry-run, затем остановить ПК-версию + синхронизировать state и поставить `CI_DRY_RUN=0`.
Подробно: `deploy/github/README.md`.

**Приоритет 2 — VPS-деплой. ОТЛОЖЕН по решению пользователя (27.11.2026).**
Работаем на ПК. Комплект `deploy/vps/` готов (3 сервиса, preflight, package.ps1, runbook),
но сервер не заводим. Не предлагать VPS заново без запроса пользователя.

Когда сервер появится — `deploy/vps/README.md`: `package.ps1 -IncludeState` → `scp`
→ `unzip` → `bash deploy/vps/install.sh`. Перед установкой остановить Windows-версию (409).

**Приоритет 3 — проверить качество на живом трафике.**
Посмотреть, что публикуется, и при необходимости тюнить промпты Curator/Editor.

**Приоритет 4 — снизить стоимость.**
Заменить Editor на `deepseek/deepseek-v4-pro-0813` (дешевле в ~5 раз), если качество устроит.

**Приоритет 5 — кросс-языковой дедуп и сохранение бэклога.**

---

## 11. Важные замечания для следующего агента

- Пользователь общается по-русски. Отвечать по-русски.
- Не запускать живые прогоны без необходимости — каждый стоит денег.
- Токен бота засветился в логах ранее — пользователь его менял. Не выводить токены в чат.
- Все механизмы проверены, но нужен реальный 24/7 хостинг.
- `state/` и `backups/` — критичные данные, не удалять.
- При изменениях в коде — перезапускать деплой через `install_startup.ps1`.
- VPS: юниты запускают бота с `--auto`, `AUTO_PUBLISH` в `.env` на это не влияет. Dry — флаг `--dry-run` в unit.
- PowerShell 5.1 читает `.ps1` без BOM как ANSI: кириллица в `.ps1` ломает парсинг. Скрипты в `deploy/` держим в ASCII.
- Автозапуск — задача `GamingNews-Watchdog` (S4U). Процессы живут в сессии 0, у них скрыты
  `CommandLine` и `Path`: не фильтровать по командной строке, останавливать через флаг +
  `Stop-ScheduledTask`.
- При установленной задаче `install_startup.ps1` / `uninstall_startup.ps1` намеренно падают
  с подсказкой — чтобы не поднять второй watchdog и не потерять управление.
- После правки кода: `.\deploy\restart_service.ps1` (мягко, с бэкапом state).
- GitHub Actions: `.github/workflows/publish-v2.yml` + `scripts/ci_cycle.py`. Только `auto`,
  кнопок нет; cron каждые 45 мин, GitHub может задержать на 5–15 мин. `state/` коммитится
  в репозиторий, поэтому **нельзя** одновременно держать live на ПК и в GitHub — дубли.
  Переключение: остановить ПК → `git add state && commit && push` → `CI_DRY_RUN=0`.
- GitHub `schedule` на бесплатных публичных раннерах фактически даёт 3–6 запусков/сутки
  вместо 32 (данные 30.11–03.12). Поэтому добавлен внешний триггер:
  `deploy/cloudflare/worker.js` + `deploy/cloudflare/README.md` — Cron Trigger раз в 45 минут
  вызывает `workflow_dispatch`. Schedule в workflow оставлен резервом.
- `queue_limit` в `SchedulerConfig`: в CI по умолчанию 20 (`QUEUE_LIMIT`), иначе очередь
  упиралась в 10 и сбор останавливался. Дневной лимит 10 по-прежнему главный ограничитель.
- Публичный репозиторий: секреты в GitHub Secrets, `.env` в git отсутствует;
  в репозитории видны код, очередь и расходы.
- `package.ps1` собирает zip вручную: `Compress-Archive` пишет `\` в именах и ломает распаковку на Linux.
