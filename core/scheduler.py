"""Планировщик: периодический сбор и постановка постов в очередь."""
from __future__ import annotations

import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from core.alerts import AlertManager
from core.backup import BackupManager
from core.config import ROOT_DIR, Settings
from core.health import Heartbeat
from core.lock import FileLock
from core.orchestrator import Orchestrator, PipelineResult
from core.queue import ModerationItem, ModerationQueue
from core.shutdown import ShutdownFlag
from core.state import StateStore, utc_now
from core.usage import summary as usage_summary


class SchedulerConfig(BaseModel):
    interval_minutes: int = 30
    collect_hours: list[int] = Field(
        default_factory=lambda: list(range(8, 23))
    )
    max_posts_per_run: int = 10
    #: Максимум активных постов в очереди. None = max_posts_per_day.
    queue_limit: int | None = None
    lock_path: Path = Field(
        default_factory=lambda: ROOT_DIR / "state" / "scheduler.lock"
    )
    stale_lock_minutes: int = 2


class CycleResult(BaseModel):
    skipped: bool = False
    reason: str = ""
    pipeline: PipelineResult | None = None
    enqueued: int = 0


class Scheduler:
    """Гоняет конвейер и складывает одобренные посты в очередь модерации."""

    def __init__(
        self,
        *,
        settings: Settings,
        orchestrator: Orchestrator,
        queue: ModerationQueue,
        state_store: StateStore | None = None,
        config: SchedulerConfig | None = None,
        candidate_fetcher: Callable[[], list] | None = None,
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
        self.orchestrator = orchestrator
        self.queue = queue
        self.state_store = state_store or StateStore(
            settings.state_path
        )
        self.config = config or SchedulerConfig()
        self.candidate_fetcher = candidate_fetcher
        self.clock = clock
        self.sleep = sleep
        self.logger = logger or logging.getLogger("scheduler")
        self.alerts = alerts
        self.heartbeat = heartbeat
        self.backup = backup
        self.shutdown = shutdown
        self.usage_path = usage_path or settings.usage_path
        self.lock = FileLock(
            self.config.lock_path,
            self.config.stale_lock_minutes,
        )

    def _in_collect_hours(self, now: datetime) -> bool:
        return now.hour in self.config.collect_hours

    def run_once(self) -> CycleResult:
        now = self.clock().astimezone(ZoneInfo(self.settings.timezone))
        if not self._in_collect_hours(now):
            return CycleResult(
                skipped=True,
                reason=f"hour {now.hour} outside collect hours",
            )

        if self.candidate_fetcher is None:
            raise ValueError("candidate_fetcher is required")

        state = self.state_store.load()
        today = now.date()
        active = [
            item
            for item in self.queue.list()
            if item.status not in ("published", "skipped")
        ]
        queue_limit = (
            self.config.queue_limit or self.settings.max_posts_per_day
        )
        if len(active) >= queue_limit:
            return CycleResult(
                skipped=True,
                reason="queue full",
            )

        published_today = 0
        for entry in state.published:
            try:
                moment = datetime.fromisoformat(entry.published_at)
            except ValueError:
                continue
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=now.tzinfo)
            if moment.astimezone(now.tzinfo).date() == today:
                published_today += 1

        scheduled_today = 0
        for item in self.queue.list(status="scheduled"):
            if not item.scheduled_at:
                continue
            try:
                moment = datetime.fromisoformat(item.scheduled_at)
            except ValueError:
                continue
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=now.tzinfo)
            if moment.astimezone(now.tzinfo).date() == today:
                scheduled_today += 1

        remaining = (
            self.settings.max_posts_per_day
            - published_today
            - scheduled_today
        )
        if remaining <= 0:
            return CycleResult(
                skipped=True,
                reason="daily cap reached",
            )

        candidates = self.candidate_fetcher()
        pipeline = self.orchestrator.run(
            candidates,
            max_posts=min(
                self.config.max_posts_per_run,
                remaining,
            ),
        )
        if not pipeline.approved:
            return CycleResult(pipeline=pipeline)

        timestamp = now.isoformat()
        items = [
            ModerationItem(
                **post.model_dump(),
                created_at=timestamp,
                updated_at=timestamp,
            )
            for post in pipeline.approved
        ]
        enqueued = self.queue.add_many(items)
        return CycleResult(pipeline=pipeline, enqueued=enqueued)

    def run_cycle(self) -> CycleResult:
        """Один цикл с алертами, heartbeat и бэкапом."""
        try:
            result = self.run_once()
        except Exception as exc:  # noqa: BLE001
            self._record_failure(exc)
            raise
        self._record_outcome(result)
        return result

    def run_forever(self) -> None:
        if not self.lock.acquire():
            raise RuntimeError(
                "Другой экземпляр планировщика уже запущен"
            )

        self.logger.info(
            "Планировщик запущен: интервал %s мин, окно сбора %s",
            self.config.interval_minutes,
            self.config.collect_hours,
        )
        self._beat("starting")
        try:
            while True:
                if self.shutdown is not None and self.shutdown.is_set():
                    self.logger.info("Получен запрос на остановку")
                    break
                self.lock.touch()
                started = time.monotonic()
                try:
                    result = self.run_cycle()
                    self._log_result(result)
                except Exception as exc:  # noqa: BLE001
                    self.logger.exception("Ошибка цикла: %s", exc)
                elapsed = time.monotonic() - started
                delay = max(
                    0.0,
                    self.config.interval_minutes * 60 - elapsed,
                )
                self._sleep_with_heartbeat(delay)
        except KeyboardInterrupt:
            self.logger.info("Остановка по Ctrl+C")
        finally:
            self._beat("stopped")
            if self.backup is not None:
                self.backup.backup_now(reason="shutdown")
            self.lock.release()

    def _sleep_with_heartbeat(self, seconds: float) -> None:
        """Спать, обновляя лок и heartbeat.

        Heartbeat нужен не только по итогам цикла: интервал 30 минут, а
        health-сервер считает компонент мёртвым уже через 10. Без отметок
        во время ожидания /healthz 25 минут из 30 отдаёт ложный 503.
        """
        deadline = time.monotonic() + seconds
        while True:
            if self.shutdown is not None and self.shutdown.is_set():
                return
            self.lock.touch()
            if self.heartbeat is not None:
                self.heartbeat.beat("ok", phase="waiting")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            self.sleep(min(30.0, remaining))

    def _record_outcome(self, result: CycleResult) -> None:
        errors = len(result.pipeline.errors) if result.pipeline else 0
        approved = len(result.pipeline.approved) if result.pipeline else 0
        if result.skipped:
            if self.alerts is not None:
                self.alerts.record_success()
            self._beat("skipped", reason=result.reason)
            return

        if errors and approved == 0:
            message = f"цикл без публикаций: {errors} ошибок"
            if self.alerts is not None:
                self.alerts.record_failure(message)
            self._beat("error", errors=errors, approved=approved)
        else:
            if self.alerts is not None:
                self.alerts.record_success()
            self._beat(
                "ok",
                errors=errors,
                approved=approved,
                enqueued=result.enqueued,
            )
        if self.backup is not None:
            self.backup.maybe_backup()

    def _record_failure(self, exc: Exception) -> None:
        message = f"{type(exc).__name__}: {exc}"
        if self.alerts is not None:
            self.alerts.record_failure(message)
        self._beat("error", error=message[:500])

    def _beat(self, status: str, **extra: object) -> None:
        if self.heartbeat is None:
            return
        payload = dict(extra)
        try:
            payload["queue"] = self.queue.counts()
        except Exception:  # noqa: BLE001 - у FakeQueue нет counts
            pass
        try:
            payload["usage_today"] = usage_summary(
                self.usage_path, tz=self.settings.timezone
            )
        except Exception:  # noqa: BLE001
            pass
        self.heartbeat.beat(status, **payload)

    def _log_result(self, result: CycleResult) -> None:
        if result.skipped:
            self.logger.info("Цикл пропущен: %s", result.reason)
            return

        stats = result.pipeline.stats if result.pipeline else {}
        self.logger.info(
            "Пайплайн: %s; в очередь модерации: %s",
            stats,
            result.enqueued,
        )
        if result.pipeline and result.pipeline.errors:
            for error in result.pipeline.errors:
                self.logger.warning(
                    "Ошибка пайплайна [%s] %s: %s",
                    error.stage,
                    error.candidate_id,
                    error.error,
                )
