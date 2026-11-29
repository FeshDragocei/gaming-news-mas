#!/usr/bin/env bash
# Установка Gaming News MAS на Linux/VPS: venv, зависимости, 3 systemd-сервиса.
# Использование:  bash deploy/vps/install.sh
# Переменные: APP_DIR, SERVICE_USER, PYTHON, SKIP_PREFLIGHT=1, SKIP_HEALTH_WAIT=1
set -euo pipefail

APP_DIR="${APP_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
PYTHON="${PYTHON:-python3}"
UNITS=(gaming-news-scheduler gaming-news-bot gaming-news-health)
HEALTH_URL="http://127.0.0.1:8099/healthz"

say() { printf '\n== %s\n' "$*"; }
warn() { printf 'ВНИМАНИЕ: %s\n' "$*" >&2; }
fail() { printf 'ОШИБКА: %s\n' "$*" >&2; exit 1; }

# --- Права -------------------------------------------------------------------
# Скрипт должен выполняться обычным пользователем: он создаёт .venv и каталоги,
# а sudo нужен только для unit-файлов.
if [ "$(id -u)" -eq 0 ]; then
    if [ -n "${SUDO_USER:-}" ]; then
        fail "не запускай через sudo — выполни: bash deploy/vps/install.sh (скрипт сам вызовет sudo)"
    fi
    SUDO=""
    SERVICE_USER="${SERVICE_USER:-root}"
    warn "работаю от root. Лучше создать отдельного пользователя, но сервисы запустятся и так."
else
    SUDO="sudo"
    SERVICE_USER="${SERVICE_USER:-$(whoami)}"
fi

[ -f "$APP_DIR/.env" ] || fail "нет $APP_DIR/.env — скопируй .env.example и заполни ключи"
[ -f "$APP_DIR/requirements.txt" ] || fail "нет $APP_DIR/requirements.txt — похоже, не тот каталог"

say "Каталог проекта: $APP_DIR"
say "Пользователь сервисов: $SERVICE_USER"

# --- Python и venv -----------------------------------------------------------
command -v "$PYTHON" >/dev/null 2>&1 || fail "$PYTHON не найден. Установи: sudo apt install -y python3 python3-venv python3-pip"
"$PYTHON" - <<'PY' || fail "нужен Python 3.10+ и модуль venv (sudo apt install -y python3-venv)"
import sys
if sys.version_info < (3, 10):
    raise SystemExit(f"Python {sys.version.split()[0]}, нужен 3.10+")
try:
    import venv  # noqa: F401
    import ensurepip  # noqa: F401
except ImportError as exc:
    raise SystemExit(f"нет venv/ensurepip: {exc}")
PY

cd "$APP_DIR"

# --- Виртуальное окружение ---------------------------------------------------
if [ ! -x .venv/bin/python ]; then
    say "Создаю .venv"
    "$PYTHON" -m venv .venv
fi
say "Ставлю зависимости"
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet -r requirements.txt

# --- Каталоги и мусор от прошлой машины --------------------------------------
mkdir -p logs state backups
# Локи и флаги остановки привязаны к конкретной машине: на новом хосте они
# заблокировали бы запуск на срок до 2 часов (см. core/lock.py).
rm -f state/scheduler.lock state/moderation_bot.lock state/watchdog.lock
rm -f state/shutdown.flag state/shutdown_scheduler.flag state/shutdown_moderation.flag

# --- Проверка настроек (без публикаций) --------------------------------------
if [ "${SKIP_PREFLIGHT:-0}" != "1" ]; then
    say "Проверяю .env, Telegram и OpenRouter"
    .venv/bin/python scripts/preflight.py || fail "preflight не прошёл — исправь и запусти снова"
fi

# --- systemd -----------------------------------------------------------------
say "Ставлю systemd-сервисы"
for unit in "${UNITS[@]}"; do
    sed \
        -e "s|__APP_DIR__|$APP_DIR|g" \
        -e "s|__SERVICE_USER__|$SERVICE_USER|g" \
        "deploy/vps/$unit.service" |
        $SUDO tee "/etc/systemd/system/$unit.service" >/dev/null
done

$SUDO systemctl daemon-reload
for unit in "${UNITS[@]}"; do
    $SUDO systemctl enable --now "$unit.service" ||
        warn "не удалось запустить $unit.service"
done

# --- Проверка живости --------------------------------------------------------
if [ "${SKIP_HEALTH_WAIT:-0}" != "1" ] && command -v curl >/dev/null 2>&1; then
    say "Жду /healthz (до 90 секунд)"
    ok=0
    for _ in $(seq 1 45); do
        if curl -fsS --max-time 2 "$HEALTH_URL" >/dev/null 2>&1; then
            ok=1
            break
        fi
        sleep 2
    done
    if [ "$ok" = "1" ]; then
        printf 'healthz: OK\n'
        curl -sS "$HEALTH_URL" || true
        printf '\n'
    else
        printf 'healthz пока не отвечает — это нормально, если сервисы ещё стартуют.\n'
        printf 'Проверь: sudo systemctl status gaming-news-scheduler gaming-news-bot gaming-news-health\n'
    fi
fi

say "Готово"
$SUDO systemctl --no-pager --lines 0 status \
    gaming-news-scheduler.service gaming-news-bot.service gaming-news-health.service || true

inactive=()
for unit in "${UNITS[@]}"; do
    if ! $SUDO systemctl is-active --quiet "$unit.service"; then
        inactive+=("$unit")
    fi
done

if [ "${#inactive[@]}" -gt 0 ]; then
    warn "не запущены: ${inactive[*]}"
    warn "смотри: journalctl -u ${inactive[0]}.service -n 100 --no-pager"
    exit 1
fi

cat <<EOF

Дальше:
  journalctl -u gaming-news-bot.service -f      # живой лог
  curl -s http://127.0.0.1:8099/healthz         # статус
  sudo systemctl restart gaming-news-bot.service

Не забудь остановить Windows-версию, иначе Telegram вернёт 409:
  (на ПК) .\\deploy\\uninstall_startup.ps1
EOF
