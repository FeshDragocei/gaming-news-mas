"""Настройки публикации из .env."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseModel):
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_moderator_chat_id: str = ""
    timezone: str = "Europe/Moscow"
    allowed_hours: list[int] = Field(default_factory=lambda: list(range(9, 22)))
    min_interval_minutes: int = 15
    max_posts_per_day: int = 10
    post_interval_minutes: int = 75
    auto_publish: bool = False
    approval_timeout_seconds: int = 3600
    state_path: Path = Field(
        default_factory=lambda: ROOT_DIR / "state" / "pipeline_state.json"
    )
    media_dir: Path = Field(
        default_factory=lambda: ROOT_DIR / "temp" / "media"
    )
    placeholder_path: Path = Field(
        default_factory=lambda: ROOT_DIR / "assets" / "placeholder.jpg"
    )
    # --- Мониторинг и надёжность ---
    alert_chat_id: str = ""
    alert_threshold: int = 3
    alert_cooldown_minutes: int = 30
    backup_dir: Path = Field(
        default_factory=lambda: ROOT_DIR / "backups"
    )
    backup_interval_minutes: int = 60
    backup_keep: int = 7
    healthcheck_url: str = ""
    usage_path: Path = Field(
        default_factory=lambda: ROOT_DIR / "state" / "usage.jsonl"
    )

    def require_telegram(self) -> None:
        missing = [
            name
            for name, value in (
                ("TELEGRAM_BOT_TOKEN", self.telegram_bot_token),
                ("TELEGRAM_CHAT_ID", self.telegram_chat_id),
                (
                    "TELEGRAM_MODERATOR_CHAT_ID",
                    self.telegram_moderator_chat_id,
                ),
            )
            if not value
        ]
        if missing:
            raise ValueError("Не заданы: " + ", ".join(missing))


def _parse_hours(value: str | None) -> list[int]:
    if not value:
        return list(range(9, 22))
    hours: set[int] = set()
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start, end = part.split("-", 1)
            hours.update(range(int(start), int(end) + 1))
        else:
            hours.add(int(part))
    return sorted(hour for hour in hours if 0 <= hour <= 23)


def load_settings(env_path: Path | None = None) -> Settings:
    load_dotenv(env_path or ROOT_DIR / ".env")
    env = os.environ
    return Settings(
        telegram_bot_token=env.get("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=env.get("TELEGRAM_CHAT_ID", "").strip(),
        telegram_moderator_chat_id=env.get(
            "TELEGRAM_MODERATOR_CHAT_ID", ""
        ).strip(),
        timezone=env.get("TIMEZONE", "Europe/Moscow").strip(),
        allowed_hours=_parse_hours(env.get("SCHEDULE_ALLOWED_HOURS")),
        min_interval_minutes=int(env.get("MIN_INTERVAL_MINUTES", "15")),
        max_posts_per_day=int(env.get("MAX_POSTS_PER_DAY", "10")),
        post_interval_minutes=int(
            env.get("POST_INTERVAL_MINUTES", "75")
        ),
        auto_publish=env.get("AUTO_PUBLISH", "").strip().lower()
        in ("1", "true", "yes", "on"),
        approval_timeout_seconds=int(
            env.get("APPROVAL_TIMEOUT_SECONDS", "3600")
        ),
        alert_chat_id=env.get("ALERT_CHAT_ID", "").strip()
        or env.get("TELEGRAM_MODERATOR_CHAT_ID", "").strip(),
        alert_threshold=int(env.get("ALERT_THRESHOLD", "3")),
        alert_cooldown_minutes=int(
            env.get("ALERT_COOLDOWN_MINUTES", "30")
        ),
        backup_interval_minutes=int(
            env.get("BACKUP_INTERVAL_MINUTES", "60")
        ),
        backup_keep=int(env.get("BACKUP_KEEP", "7")),
        healthcheck_url=env.get("HEALTHCHECK_URL", "").strip(),
    )
