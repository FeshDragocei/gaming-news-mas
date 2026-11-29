"""Постоянный бот модерации: кнопки, ответы и публикация."""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from core.alerts import AlertManager
from core.backup import BackupManager
from core.config import Settings
from core.health import Heartbeat
from core.lock import FileLock
from core.publisher import Publisher
from core.queue import ModerationItem, ModerationQueue
from core.schedule import ScheduleConfig, next_slot
from core.shutdown import ShutdownFlag
from core.state import StateStore, utc_now
from core.telegram import TelegramClient, TelegramError
from core.usage import summary as usage_summary


class ModerationBot:
    """Единственный поллер getUpdates. Переживает перезапуск."""

    def __init__(
        self,
        *,
        settings: Settings,
        telegram: TelegramClient,
        queue: ModerationQueue,
        publisher: Publisher,
        state_store: StateStore,
        offset_path: Path,
        poll_seconds: int = 25,
        max_human_rewrites: int = 2,
        dry_run: bool = False,
        auto_publish: bool = False,
        clock: Callable[[], datetime] = utc_now,
        sleep: Callable[[float], None] = time.sleep,
        logger: logging.Logger | None = None,
        alerts: AlertManager | None = None,
        heartbeat: Heartbeat | None = None,
        backup: BackupManager | None = None,
        shutdown: ShutdownFlag | None = None,
        usage_path: Path | None = None,
    ) -> None:
        self.settings = settings
        self.telegram = telegram
        self.queue = queue
        self.publisher = publisher
        self.state_store = state_store
        self.offset_path = offset_path
        self.poll_seconds = poll_seconds
        self.max_human_rewrites = max_human_rewrites
        self.dry_run = dry_run
        self.auto_publish = auto_publish
        self.clock = clock
        self.sleep = sleep
        self.logger = logger or logging.getLogger("moderation")
        self.alerts = alerts
        self.heartbeat = heartbeat
        self.backup = backup
        self.shutdown = shutdown
        self.usage_path = usage_path or settings.usage_path
        self.lock = FileLock(
            settings.state_path.parent / "moderation_bot.lock",
            stale_after_minutes=2,
        )
        self.offset = self._load_offset()

    def _load_offset(self) -> int | None:
        if not self.offset_path.exists():
            return None
        try:
            data = json.loads(
                self.offset_path.read_text(encoding="utf-8")
            )
            value = data.get("last_update_id")
            return int(value) if value is not None else None
        except (OSError, ValueError):
            return None

    def _save_offset(self) -> None:
        if self.offset is None:
            return
        self.offset_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.offset_path.with_suffix(
            self.offset_path.suffix + ".tmp"
        )
        tmp.write_text(
            json.dumps({"last_update_id": self.offset}),
            encoding="utf-8",
        )
        tmp.replace(self.offset_path)

    def run_forever(self) -> None:
        if not self.lock.acquire():
            raise RuntimeError(
                "Другой экземпляр бота модерации уже запущен"
            )
        self.logger.info("Бот модерации запущен")
        self._beat("starting")
        try:
            self.send_new_previews()
            self.publish_due()
            while True:
                if self.shutdown is not None and self.shutdown.is_set():
                    self.logger.info("Получен запрос на остановку")
                    break
                self.lock.touch()
                try:
                    updates = self.telegram.get_updates(
                        offset=self.offset,
                        timeout=self.poll_seconds,
                        allowed_updates=["callback_query", "message"],
                    )
                except TelegramError as exc:
                    self.logger.error("getUpdates: %s", exc)
                    if self.alerts is not None:
                        self.alerts.record_failure(
                            f"getUpdates: {exc}"
                        )
                    self._beat("error", error=str(exc)[:500])
                    self.sleep(self.poll_seconds)
                    continue

                if self.alerts is not None:
                    self.alerts.record_success()
                for update in updates:
                    self.offset = int(update["update_id"]) + 1
                    try:
                        self._handle_update(update)
                    except Exception as exc:  # noqa: BLE001
                        self.logger.exception(
                            "Ошибка обработки update: %s", exc
                        )
                        if self.alerts is not None:
                            self.alerts.record_failure(
                                f"update: {exc}"
                            )
                if updates:
                    self._save_offset()
                self.send_new_previews()
                self.publish_due()
                self._beat("ok", updates=len(updates))
                if self.backup is not None:
                    self.backup.maybe_backup()
        except KeyboardInterrupt:
            self.logger.info("Остановка по Ctrl+C")
        finally:
            self._beat("stopped")
            self._save_offset()
            if self.backup is not None:
                self.backup.backup_now(reason="shutdown")
            self.lock.release()

    def _beat(self, status: str, **extra: object) -> None:
        if self.heartbeat is None:
            return
        payload = dict(extra)
        try:
            payload["queue"] = self.queue.counts()
        except Exception:  # noqa: BLE001
            pass
        try:
            payload["usage_today"] = usage_summary(
                self.usage_path, tz=self.settings.timezone
            )
        except Exception:  # noqa: BLE001
            pass
        self.heartbeat.beat(status, **payload)

    def process_once(self) -> int:
        """Отправить новые превью и обработать текущую пачку updates."""
        self.send_new_previews()
        self.publish_due()
        updates = self.telegram.get_updates(
            offset=self.offset,
            timeout=0,
            allowed_updates=["callback_query", "message"],
        )
        for update in updates:
            self.offset = int(update["update_id"]) + 1
            try:
                self._handle_update(update)
            except Exception as exc:  # noqa: BLE001
                self.logger.exception("Ошибка обработки update: %s", exc)
        if updates:
            self._save_offset()
        self.send_new_previews()
        self.publish_due()
        return len(updates)

    def send_new_previews(self) -> int:
        if self.auto_publish:
            return self.auto_schedule_new()

        sent = 0
        for item in self.queue.list(status="new"):
            try:
                preview_id = self.publisher.send_preview(item)
                self.queue.update(
                    item.candidate.id,
                    status="preview_sent",
                    preview_message_id=preview_id,
                )
                sent += 1
            except Exception as exc:  # noqa: BLE001
                self.logger.exception(
                    "Не удалось отправить превью %s: %s",
                    item.candidate.id,
                    exc,
                )
        return sent

    def auto_schedule_new(self) -> int:
        """Автономный режим: сразу ставим новые посты в слоты."""
        scheduled = 0
        for item in self.queue.list(status="new"):
            slot = self._next_slot()
            self.queue.update(
                item.candidate.id,
                status="scheduled",
                scheduled_at=slot.isoformat(),
                feedback="auto",
            )
            self.telegram.send_message(
                self.settings.telegram_moderator_chat_id,
                f"Автопубликация: {item.draft.headline}\n"
                f"Слот: {slot:%d.%m %H:%M}",
            )
            scheduled += 1
        return scheduled

    def _schedule_config(self) -> ScheduleConfig:
        return ScheduleConfig(
            allowed_hours=self.settings.allowed_hours,
            min_interval_minutes=self.settings.min_interval_minutes,
            max_posts_per_day=self.settings.max_posts_per_day,
            post_interval_minutes=self.settings.post_interval_minutes,
        )

    def _next_slot(
        self,
        exclude_id: str | None = None,
        now: datetime | None = None,
    ) -> datetime:
        current = now or self.clock().astimezone(
            ZoneInfo(self.settings.timezone)
        )
        state = self.state_store.load()
        scheduled: list[datetime] = []
        for queued in self.queue.list(status="scheduled"):
            if exclude_id and queued.candidate.id == exclude_id:
                continue
            if not queued.scheduled_at:
                continue
            try:
                moment = datetime.fromisoformat(queued.scheduled_at)
            except ValueError:
                continue
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=current.tzinfo)
            scheduled.append(moment.astimezone(current.tzinfo))
        return next_slot(
            current,
            state,
            self._schedule_config(),
            scheduled,
        )

    def publish_due(self) -> int:
        """Опубликовать всё, чей слот уже наступил."""
        now = self.clock().astimezone(ZoneInfo(self.settings.timezone))
        published = 0

        for item in self.queue.list(status="scheduled"):
            if not item.scheduled_at:
                continue
            try:
                moment = datetime.fromisoformat(item.scheduled_at)
            except ValueError:
                continue
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=now.tzinfo)
            if moment.astimezone(now.tzinfo) > now:
                continue

            if self.dry_run:
                self.publisher.discard_post(item)
                self.queue.update(
                    item.candidate.id,
                    status="published",
                    feedback="dry-run",
                )
                self.telegram.send_message(
                    self.settings.telegram_moderator_chat_id,
                    f"Опубликовано (dry-run): {item.draft.headline}",
                )
                published += 1
                continue

            try:
                outcome = self.publisher.publish_post(item)
            except Exception as exc:  # noqa: BLE001
                self.logger.exception(
                    "Ошибка публикации %s: %s",
                    item.candidate.id,
                    exc,
                )
                continue

            if outcome.published:
                self.queue.update(
                    item.candidate.id,
                    status="published",
                )
                self.telegram.send_message(
                    self.settings.telegram_moderator_chat_id,
                    f"Опубликовано: {item.draft.headline}",
                )
                published += 1
            else:
                config = self._schedule_config()
                retry_at = now + timedelta(
                    minutes=max(1, config.post_interval_minutes)
                )
                new_slot = self._next_slot(
                    exclude_id=item.candidate.id,
                    now=retry_at,
                )
                self.queue.update(
                    item.candidate.id,
                    status="scheduled",
                    scheduled_at=new_slot.isoformat(),
                )
                self.logger.warning(
                    "Не удалось опубликовать %s: %s; новый слот %s",
                    item.candidate.id,
                    outcome.reason,
                    new_slot,
                )

        return published

    def _handle_update(self, update: dict) -> None:
        query = update.get("callback_query")
        if query:
            self._handle_callback(query)
            return
        message = update.get("message")
        if message:
            self._handle_message(message)

    def _handle_callback(self, query: dict) -> None:
        callback_id = str(query.get("id", ""))
        data = str(query.get("data", ""))
        action, _, item_id = data.partition(":")
        item = self.queue.get(item_id)

        if item is None:
            self._answer(callback_id, "Пост не найден")
            return
        if item.status in ("published", "skipped"):
            self._answer(callback_id, "Уже обработано")
            return

        if action == "approve":
            slot = self._next_slot()
            self.queue.update(
                item.candidate.id,
                status="scheduled",
                scheduled_at=slot.isoformat(),
            )
            self._close_preview(
                item, f"Запланировано на {slot:%H:%M}"
            )
            self._answer(
                callback_id,
                f"Запланировано на {slot:%H:%M}",
            )
            self.telegram.send_message(
                self.settings.telegram_moderator_chat_id,
                f"Запланировано: {item.draft.headline}\n"
                f"{slot:%d.%m %H:%M}",
            )
            return

        if action == "skip":
            self.publisher.reject_post(item, "human skip")
            self.queue.update(item.candidate.id, status="skipped")
            self._close_preview(item, "Пропущено")
            self._answer(callback_id, "Пропущено")
            return

        if action == "rewrite":
            self.queue.update(
                item.candidate.id,
                status="rewrite_requested",
            )
            self._answer(
                callback_id,
                "Ответьте на сообщение с постом текстом с замечаниями",
            )
            return

        self._answer(callback_id, "Неизвестное действие")

    def _handle_message(self, message: dict) -> None:
        reply_to = (message.get("reply_to_message") or {}).get(
            "message_id"
        )
        text = str(message.get("text") or "").strip()
        if reply_to is None or not text:
            return

        item = self._find_by_preview(int(reply_to))
        if item is None:
            return
        if item.status not in ("preview_sent", "rewrite_requested"):
            self.telegram.send_message(
                self.settings.telegram_moderator_chat_id,
                "Этот пост уже обработан.",
            )
            return
        if item.human_rewrites >= self.max_human_rewrites:
            self.telegram.send_message(
                self.settings.telegram_moderator_chat_id,
                "Лимит переписываний достигнут. Нажмите "
                "«Опубликовать» или «Пропустить».",
            )
            return

        try:
            updated = self.publisher.rewrite_post(item, text)
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("Ошибка переписывания: %s", exc)
            self.telegram.send_message(
                self.settings.telegram_moderator_chat_id,
                f"Не удалось переписать: {exc}",
            )
            return

        self._close_preview(item, "Переписано")
        self.queue.update(
            item.candidate.id,
            draft=updated.draft,
            editor_verdict=updated.editor_verdict,
            rewrites=updated.rewrites,
            human_rewrites=item.human_rewrites + 1,
            status="new",
            preview_message_id=None,
            feedback=text,
        )
        self.telegram.send_message(
            self.settings.telegram_moderator_chat_id,
            "Принято, готовлю новое превью.",
        )

    def _find_by_preview(
        self, message_id: int
    ) -> ModerationItem | None:
        for item in self.queue.list():
            if item.preview_message_id == message_id:
                return item
        return None

    def _close_preview(
        self, item: ModerationItem, label: str
    ) -> None:
        if not item.preview_message_id:
            return
        try:
            self.telegram.edit_message_reply_markup(
                self.settings.telegram_moderator_chat_id,
                item.preview_message_id,
                {"inline_keyboard": []},
            )
        except TelegramError as exc:
            self.logger.warning(
                "Не удалось убрать кнопки (%s): %s", label, exc
            )

    def _answer(self, callback_id: str, text: str) -> None:
        try:
            self.telegram.answer_callback_query(callback_id, text)
        except TelegramError as exc:
            self.logger.warning("answerCallbackQuery: %s", exc)
