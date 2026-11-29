# VPS-деплой (Linux, 24/7)

Боевой запуск на сервере: планировщик + бот модерации + healthcheck, всё под systemd,
автоперезапуск при падении, бэкапы state раз в час.

Минимальная машина: **Ubuntu 22.04/24.04, 1 vCPU, 1 ГБ RAM, 10 ГБ диска**, x86_64 или ARM64.

## 0. Что нужно от тебя

1. Сервер с SSH-доступом (пароль или ключ).
2. Этот проект, собранный в zip: `.\deploy\vps\package.ps1`.
3. Windows-версия остановлена — иначе Telegram отдаст `409 Conflict` (два `getUpdates`).

## 1. Где взять сервер

| Вариант | Цена | Плюсы | Минусы |
|---|---|---|---|
| **Oracle Cloud Free Tier** | 0 | ARM 4 CPU / 24 ГБ RAM, бессрочно | нужна карта, в части регионов нет ARM-ёмкости |
| Hetzner CX22 | ~€4/мес | быстрый, стабильный, EU | не бесплатно |
| Contabo VPS S | ~€5/мес | много ресурсов | медленнее диск |
| Google Cloud / AWS free tier | 0 (12 мес) | просто | лимиты трафика, потом платно |
| Raspberry Pi дома | цена железа | полный контроль | питание, интернет, белый IP не нужен |

Для Oracle: при создании инстанса выбери **Ubuntu 24.04 (aarch64)** и образ с 1–2 OCPU.
Если пишет «Out of capacity» — попробуй другой Availability Domain или регион.
Входящие порты открывать не нужно: бот сам ходит в Telegram и OpenRouter.

## 2. Подготовка сервера

```bash
ssh ubuntu@SERVER

sudo apt update
sudo apt install -y python3 python3-venv python3-pip curl unzip rsync ca-certificates
```

Если зашёл как `root` — создай пользователя, сервисы от root не запускаются:

```bash
adduser gnm
usermod -aG sudo gnm
su - gnm
```

Часовой пояс сервера не важен: расписание считается по `TIMEZONE` из `.env`.
Логи приложения — в UTC-подобном формате systemd, это нормально.

## 3. Сборка и загрузка

На Windows, в корне проекта:

```powershell
cd "C:\Users\FeshD\Documents\Default Project\gaming-news-mas"

# без истории (чистый старт)
.\deploy\vps\package.ps1

# с историей: дедуп, очередь, бэклог, счётчики публикаций
.\deploy\vps\package.ps1 -IncludeState
```

Скрипт кладёт `gaming-news-mas-vps.zip` в корень проекта, исключая `.venv`, `logs`,
`backups`, `__pycache__` и **локи/флаги** прошлой машины (иначе сервисы не стартуют
до 2 часов). `.env` внутрь попадает — не выкладывай архив публично.

```powershell
scp .\gaming-news-mas-vps.zip ubuntu@SERVER:~/gnm.zip
ssh ubuntu@SERVER
```

```bash
mkdir -p ~/gaming-news-mas
unzip -q ~/gnm.zip -d ~/gaming-news-mas
cd ~/gaming-news-mas
```

## 4. Установка

```bash
bash deploy/vps/install.sh
```

Скрипт по шагам:

1. проверяет Python 3.10+, `venv` и наличие `.env`;
2. создаёт `.venv` и ставит `requirements.txt`;
3. создаёт `logs/`, `state/`, `backups/`, чистит чужие локи;
4. запускает `scripts/preflight.py` — проверка `.env`, Telegram (`getMe`, доступ к каналу,
   права админа), OpenRouter, источников, каталогов. Публикаций не делает;
5. ставит три unit-файла и включает их;
6. до 90 секунд ждёт `http://127.0.0.1:8099/healthz`.

Пропустить проверки при повторной установке:

```bash
SKIP_PREFLIGHT=1 bash deploy/vps/install.sh
```

## 5. Проверка

```bash
sudo systemctl status gaming-news-scheduler.service
sudo systemctl status gaming-news-bot.service
sudo systemctl status gaming-news-health.service

curl -s http://127.0.0.1:8099/healthz
journalctl -u gaming-news-bot.service -f
```

`healthz` отдаёт `200`, когда оба heartbeat-файла свежие (`state/heartbeat_*.json`),
иначе `503` с подробностями по компонентам.

Логи приложения (ротация 5 МБ × 3 файла):

```
logs/scheduler.log
logs/moderation.log
```

## 6. Не забыть остановить Windows-версию

Пока работает постоянный бот, второй процесс с тем же токеном получит от Telegram
`409 Conflict: terminated by other getUpdates request`.

```powershell
.\deploy\uninstall_startup.ps1
```

Проверка, что на VPS бот живой после этого:

```bash
journalctl -u gaming-news-bot.service -n 50 --no-pager
```

## 7. Режим публикации

Unit бота запускается с `--auto` (live). Итоговое поведение:

- `AUTO_PUBLISH=true` в `.env` — публикация без аппрува, по слотам;
- `AUTO_PUBLISH=false` — посты уходят в чат модерации с кнопками.

Полный dry-run (ничего не публикует) — добавь флаг в unit:

```bash
sudo systemctl edit --full gaming-news-bot.service
# ExecStart=... run_moderation_bot.py --auto --dry-run
sudo systemctl daemon-reload
sudo systemctl restart gaming-news-bot.service
```

## 8. Обновление кода

На Windows собери новый архив и загрузи только изменённые каталоги:

```powershell
.\deploy\vps\package.ps1 -IncludeState
scp .\gaming-news-mas-vps.zip ubuntu@SERVER:~/gnm-new.zip
```

На сервере (state и `.env` не трогаем):

```bash
cd ~
rm -rf gnm-new && mkdir gnm-new
unzip -q gnm-new.zip -d gnm-new
rsync -a --exclude .env --exclude state --exclude logs --exclude backups \
      gnm-new/ ~/gaming-news-mas/
cd ~/gaming-news-mas
.venv/bin/pip install -q -r requirements.txt
bash deploy/vps/install.sh          # перезапишет unit-файлы, preflight, рестарт
```

Только рестарт после правки `.env`:

```bash
sudo systemctl restart gaming-news-scheduler.service gaming-news-bot.service
```

## 9. Эксплуатация

| Задача | Команда |
|---|---|
| Статус | `systemctl status gaming-news-scheduler gaming-news-bot gaming-news-health` |
| Логи | `journalctl -u gaming-news-bot -f` |
| Перезапуск | `sudo systemctl restart gaming-news-bot` |
| Остановка | `sudo systemctl stop gaming-news-bot` |
| Бэкапы | `ls -lh backups/` (раз в час + при остановке, 7 копий) |
| Ручной бэкап | `.venv/bin/python scripts/backup_state.py` |
| Расходы | `.venv/bin/python scripts/usage_report.py` |
| Удалить сервисы | `bash deploy/vps/uninstall.sh` |

**Внешний мониторинг.** Порт 8099 слушает только localhost — наружу его открывать не надо.
Вместо этого заведи чек в healthchecks.io и впиши URL в `.env`:

```env
HEALTHCHECK_URL=https://hc-ping.com/xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
```

Оба процесса пингуют его при heartbeat; пропуск пингов дольше периода = письмо/телеграм
от сервиса. Это ловит и «сервер лежит», и «процесс завис».

Мониторинг с ноутбука через SSH-туннель:

```powershell
ssh -N -L 8099:127.0.0.1:8099 ubuntu@SERVER
# затем http://127.0.0.1:8099/healthz
```

**Диск.** Логи ротируются, бэкапы тоже. Если диск < 10 ГБ, раз в месяц проверяй
`du -sh ~/gaming-news-mas/* | sort -h`.

## 10. Если что-то не так

| Симптом | Причина | Что делать |
|---|---|---|
| `409 Conflict` в логе бота | работает вторая копия с тем же токеном | останови Windows-версию, `sudo systemctl restart gaming-news-bot` |
| `Другой экземпляр планировщика уже запущен` | остался `state/scheduler.lock` | `rm -f state/*.lock && sudo systemctl restart gaming-news-scheduler` |
| `healthz` = 503 | heartbeats старше 10 мин или статус `error` | `curl -s http://127.0.0.1:8099/healthz`, смотри блок `components` |
| `getUpdates` timeout / сеть | нет выхода в интернет | `curl -s https://api.telegram.org`; проверь firewall/прокси |
| `preflight`: бот не админ | нет прав в канале | добавь бота админом канала с правом публикации |
| `preflight`: OpenRouter HTTP 403 | ключ/лимит | проверь ключ и баланс на openrouter.ai |
| `ModuleNotFoundError: zoneinfo` / странное время | нет tzdata | `sudo apt install -y tzdata`, затем рестарт |
| Сервис падает каждые 10 с | ошибка в `.env` или коде | `journalctl -u gaming-news-bot -n 100 --no-pager` |
| `status=203/EXEC` | нет `.venv/bin/python` | `cd ~/gaming-news-mas && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt` |
| ARM: Pillow не ставится | нет wheel под aarch64 | `sudo apt install -y build-essential libjpeg-dev zlib1g-dev`, переустанови |

## 11. Что делает systemd

| Unit | Команда | Назначение |
|---|---|---|
| `gaming-news-scheduler` | `run_scheduler.py --interval 30` | сбор RSS, Curator/Writer/Editor, очередь |
| `gaming-news-bot` | `run_moderation_bot.py --auto` | слоты, публикация в канал, кнопки |
| `gaming-news-health` | `health_server.py --port 8099` | HTTP-статус для монитора |

Общее:

- `Restart=always`, `RestartSec=10` — падение лечится само;
- `KillSignal=SIGTERM`, `TimeoutStopSec=90` — при остановке процессы дописывают state,
  делают бэкап и снимают лок;
- у каждого сервиса **свой** файл-флаг (`SHUTDOWN_FLAG` в unit), поэтому рестарт
  планировщика не останавливает бота;
- `ProtectSystem=full`, `NoNewPrivileges`, `PrivateTmp` — базовая изоляция;
- никаких входящих портов, кроме localhost:8099.
