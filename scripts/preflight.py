"""Проверка готовности к боевому запуску. Ничего не публикует и не тратит токены.

Запуск:
    .venv/bin/python scripts/preflight.py        # Linux/VPS
    .venv\\Scripts\\python.exe scripts\\preflight.py  # Windows

Код возврата 1 — есть критичная проблема, запускать нельзя.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import httpx  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from core.config import load_settings  # noqa: E402
from core.rss import load_sources  # noqa: E402
from core.telegram import TelegramClient, TelegramError  # noqa: E402

OK = "ok"
WARN = "warn"
FAIL = "fail"

results: list[tuple[str, str]] = []


def check(level: str, message: str) -> None:
    results.append((level, message))
    mark = {OK: "[ ok ]", WARN: "[warn]", FAIL: "[FAIL]"}[level]
    print(f"{mark} {message}")


def main() -> int:
    load_dotenv(ROOT / ".env")

    # --- Файлы и каталоги ----------------------------------------------------
    if not (ROOT / ".env").exists():
        check(FAIL, "нет .env — скопируй .env.example и заполни ключи")
    else:
        check(OK, ".env найден")

    try:
        settings = load_settings()
        check(OK, "настройки прочитаны")
    except Exception as exc:  # noqa: BLE001
        check(FAIL, f"настройки не читаются: {exc}")
        return 1

    try:
        from zoneinfo import ZoneInfo

        ZoneInfo(settings.timezone)
        check(OK, f"часовой пояс {settings.timezone}")
    except Exception as exc:  # noqa: BLE001
        check(FAIL, f"неизвестный часовой пояс {settings.timezone}: {exc}")

    for name in ("logs", "state", "backups"):
        path = ROOT / name
        try:
            path.mkdir(parents=True, exist_ok=True)
            probe = path / ".preflight.tmp"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            check(OK, f"каталог {name}/ доступен на запись")
        except OSError as exc:
            check(FAIL, f"каталог {name}/ недоступен: {exc}")

    import time

    for lock in (
        "scheduler.lock",
        "moderation_bot.lock",
        "watchdog.lock",
    ):
        path = ROOT / "state" / lock
        if not path.exists():
            continue
        try:
            age = time.time() - path.stat().st_mtime
        except OSError:
            continue
        if age < 300:
            check(OK, f"state/{lock}: активный процесс")
        else:
            check(
                WARN,
                f"state/{lock} не обновлялся {age / 60:.0f} мин — "
                "остался с прошлой машины, удали перед стартом",
            )

    placeholder = settings.placeholder_path
    if placeholder.exists():
        check(OK, f"заглушка картинки: {placeholder.name}")
    else:
        check(WARN, f"нет заглушки {placeholder} — посты без картинки могут падать")

    sources_path = ROOT / "config" / "sources.yaml"
    try:
        sources = load_sources(sources_path)
        enabled = [s for s in sources if s.get("enabled", True)]
        level = OK if len(enabled) >= 10 else WARN
        check(level, f"RSS-источников: {len(sources)} (включено {len(enabled)})")
    except Exception as exc:  # noqa: BLE001
        check(FAIL, f"config/sources.yaml не читается: {exc}")

    # --- Ключи ---------------------------------------------------------------
    import os

    openrouter_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if openrouter_key:
        check(OK, "OPENROUTER_API_KEY задан")
    else:
        check(FAIL, "OPENROUTER_API_KEY пуст")

    missing = [
        name
        for name, value in (
            ("TELEGRAM_BOT_TOKEN", settings.telegram_bot_token),
            ("TELEGRAM_CHAT_ID", settings.telegram_chat_id),
            ("TELEGRAM_MODERATOR_CHAT_ID", settings.telegram_moderator_chat_id),
        )
        if not value
    ]
    if missing:
        check(FAIL, "не заданы: " + ", ".join(missing))

    mode = "auto" if settings.auto_publish else "manual"
    check(OK, f"AUTO_PUBLISH={settings.auto_publish} (режим {mode})")
    mode_file = ROOT / "state" / "publish_mode.txt"
    if mode_file.exists():
        try:
            declared = mode_file.read_text(encoding="utf-8").strip()
            check(OK, f"state/publish_mode.txt={declared}")
        except OSError:
            pass
    check(
        OK,
        f"окно {settings.allowed_hours[0] if settings.allowed_hours else '-'}"
        f"–{settings.allowed_hours[-1] if settings.allowed_hours else '-'}, "
        f"интервал {settings.post_interval_minutes} мин, "
        f"максимум {settings.max_posts_per_day}/день",
    )

    # --- OpenRouter ----------------------------------------------------------
    if openrouter_key:
        try:
            response = httpx.get(
                "https://openrouter.ai/api/v1/key",
                headers={"Authorization": f"Bearer {openrouter_key}"},
                timeout=15.0,
            )
            if response.status_code == 200:
                data = response.json().get("data", {})
                remaining = data.get("limit_remaining")
                human = "без лимита" if remaining is None else str(remaining)
                check(OK, f"OpenRouter доступен, остаток лимита: {human}")
            else:
                check(
                    WARN,
                    f"OpenRouter /key вернул HTTP {response.status_code}",
                )
        except httpx.HTTPError as exc:
            check(WARN, f"OpenRouter недоступен из этой сети: {exc}")

    # --- Telegram ------------------------------------------------------------
    if settings.telegram_bot_token and not missing:
        client = TelegramClient(settings.telegram_bot_token, max_retries=2)
        bot_id = 0
        try:
            me = client.call("getMe")
            bot_id = int(me.get("id", 0))
            check(OK, f"бот @{me.get('username')} (id {bot_id})")
        except TelegramError as exc:
            check(FAIL, f"getMe: {exc}")

        if bot_id:
            try:
                chat = client.call("getChat", {"chat_id": settings.telegram_chat_id})
                check(
                    OK,
                    f"канал {chat.get('title') or chat.get('username')} "
                    f"({chat.get('type')})",
                )
                member = client.call(
                    "getChatMember",
                    {"chat_id": settings.telegram_chat_id, "user_id": bot_id},
                )
                status = member.get("status", "unknown")
                if status in ("administrator", "creator"):
                    check(OK, f"права бота в канале: {status}")
                else:
                    check(
                        FAIL,
                        f"бот не админ канала (статус {status}) — публикация не пройдёт",
                    )
            except TelegramError as exc:
                check(FAIL, f"доступ к каналу: {exc}")

            try:
                chat = client.call(
                    "getChat", {"chat_id": settings.telegram_moderator_chat_id}
                )
                check(
                    OK,
                    f"чат модерации: {chat.get('title') or chat.get('username')} "
                    f"({chat.get('type')})",
                )
            except TelegramError as exc:
                check(FAIL, f"чат модерации: {exc}")

    failures = [msg for level, msg in results if level == FAIL]
    warnings = [msg for level, msg in results if level == WARN]
    print()
    print(f"Итог: {len(failures)} ошибок, {len(warnings)} предупреждений")
    if failures:
        print("Исправь ошибки выше — иначе боевой запуск небезопасен.")
        return 1
    print("Можно запускать.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
