"""Алерты в Telegram при падении пайплайна или серии ошибок."""
from __future__ import annotations

import html
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel


class AlertState(BaseModel):
    """Состояние алертов между запусками."""

    consecutive_failures: int = 0
    last_alert_at: str | None = None
    last_ok_at: str | None = None
    last_error: str | None = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


class AlertManager:
    """Считает ошибки подряд и присылает алерт с cooldown.

    Работает без Telegram (просто пишет в лог), если клиент не передан.
    """

    def __init__(
        self,
        *,
        name: str,
        state_path: Path,
        telegram: Any | None = None,
        chat_id: str = "",
        threshold: int = 3,
        cooldown_minutes: int = 30,
        clock: Any | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.name = name
        self.state_path = state_path
        self.telegram = telegram
        self.chat_id = chat_id
        self.threshold = max(1, threshold)
        self.cooldown_minutes = max(0, cooldown_minutes)
        self.clock = clock or _utc_now
        self.logger = logger or logging.getLogger("alerts")
        self.state = self._load()

    def _load(self) -> AlertState:
        if not self.state_path.exists():
            return AlertState()
        try:
            return AlertState.model_validate_json(
                self.state_path.read_text(encoding="utf-8")
            )
        except Exception:  # noqa: BLE001
            return AlertState()

    def _save(self) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(
                self.state.model_dump_json(indent=2), encoding="utf-8"
            )
            tmp.replace(self.state_path)
        except OSError as exc:
            self.logger.warning("Не удалось сохранить alerts: %s", exc)

    def _cooldown_passed(self, now: datetime) -> bool:
        last = _parse(self.state.last_alert_at)
        if last is None:
            return True
        return now - last >= timedelta(minutes=self.cooldown_minutes)

    def record_failure(self, error: str) -> bool:
        """Увеличивает счётчик. Возвращает True, если алерт отправлен."""
        now = self.clock()
        self.state.consecutive_failures += 1
        self.state.last_error = error[:800]
        should_alert = (
            self.state.consecutive_failures >= self.threshold
            and self._cooldown_passed(now)
        )
        sent = False
        if should_alert:
            text = (
                f"⚠️ <b>{html.escape(self.name)}</b>: "
                f"{self.state.consecutive_failures} ошибок подряд.\n"
                f"Последняя: {html.escape(error[:500])}"
            )
            sent = self._send(text)
            if sent:
                self.state.last_alert_at = now.isoformat()
            else:
                self.logger.warning(
                    "Алерт не отправлен (нет Telegram): %s", error[:200]
                )
        self._save()
        return sent

    def record_success(self) -> bool:
        """Сбрасывает счётчик. Возвращает True, если отправлено восстановление."""
        now = self.clock()
        was_failing = self.state.consecutive_failures >= self.threshold
        self.state.consecutive_failures = 0
        self.state.last_ok_at = now.isoformat()
        recovered = False
        if was_failing:
            text = (
                f"✅ <b>{html.escape(self.name)}</b>: восстановлено, "
                "ошибки больше не повторяются."
            )
            recovered = self._send(text)
        self._save()
        return recovered

    def notify(self, text: str) -> bool:
        """Разовое уведомление без изменения счётчика."""
        return self._send(text)

    def _send(self, text: str) -> bool:
        if self.telegram is None or not self.chat_id:
            return False
        try:
            self.telegram.send_message(self.chat_id, text)
            return True
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("Telegram alert failed: %s", exc)
            return False
