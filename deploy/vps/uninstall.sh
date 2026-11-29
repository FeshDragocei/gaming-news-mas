#!/usr/bin/env bash
# Удаление сервисов Gaming News MAS. Данные (state/, backups/, logs/) остаются.
# Использование: bash deploy/vps/uninstall.sh [--purge]
set -euo pipefail

APP_DIR="${APP_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
UNITS=(gaming-news-scheduler gaming-news-bot gaming-news-health)

if [ "$(id -u)" -eq 0 ]; then
    SUDO=""
else
    SUDO="sudo"
fi

echo "Останавливаю и удаляю сервисы"
for unit in "${UNITS[@]}"; do
    $SUDO systemctl disable --now "$unit.service" 2>/dev/null || true
    $SUDO rm -f "/etc/systemd/system/$unit.service"
done
$SUDO systemctl daemon-reload
$SUDO systemctl reset-failed 2>/dev/null || true

if [ "${1:-}" = "--purge" ]; then
    echo "Удаляю .venv и логи"
    rm -rf "$APP_DIR/.venv" "$APP_DIR/logs"
fi

echo "Готово. state/ и backups/ сохранены в $APP_DIR"
