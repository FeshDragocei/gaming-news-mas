"""Один цикл пайплайна для GitHub Actions: без постоянных процессов.

Запуск:
    python scripts/ci_cycle.py                 # live-цикл
    python scripts/ci_cycle.py --dry-run       # собрать, но не публиковать
    python scripts/ci_cycle.py --no-collect    # только публикация
    python scripts/ci_cycle.py --no-publish    # только сбор

Логика:
1. публикуем посты, чей слот уже наступил;
2. если сейчас окно сбора, очередь не полна и лимит не исчерпан — собираем новости;
3. ставим новые посты в слоты;
4. сохраняем state (workflow коммитит его в репозиторий).

Токены и настройки берутся из переменных окружения (GitHub Secrets).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from core.config import Settings, load_settings  # noqa: E402
from core.orchestrator import Orchestrator, PipelineConfig  # noqa: E402
from core.publisher import Publisher  # noqa: E402
from core.queue import ModerationItem, ModerationQueue  # noqa: E402
from core.rss import fetch_candidates, load_sources  # noqa: E402
from core.schedule import ScheduleConfig, next_slot  # noqa: E402
from core.scheduler import Scheduler, SchedulerConfig  # noqa: E402
from core.state import StateData, StateStore  # noqa: E402
from core.telegram import TelegramClient  # noqa: E402
from core.usage import summary as usage_summary  # noqa: E402

log = logging.getLogger("ci_cycle")


def schedule_config(settings: Settings) -> ScheduleConfig:
    return ScheduleConfig(
        allowed_hours=settings.allowed_hours,
        min_interval_minutes=settings.min_interval_minutes,
        max_posts_per_day=settings.max_posts_per_day,
        post_interval_minutes=settings.post_interval_minutes,
    )


def _parse_moment(value: str | None, tz) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=tz)
    return moment.astimezone(tz)


def _is_due(item: ModerationItem, now: datetime) -> bool:
    moment = _parse_moment(item.scheduled_at, now.tzinfo)
    return moment is not None and moment <= now


def _scheduled_moments(
    queue: ModerationQueue,
    now: datetime,
    exclude_id: str | None = None,
) -> list[datetime]:
    moments: list[datetime] = []
    for queued in queue.list(status="scheduled"):
        if exclude_id and queued.candidate.id == exclude_id:
            continue
        moment = _parse_moment(queued.scheduled_at, now.tzinfo)
        if moment is not None:
            moments.append(moment)
    return moments


def next_free_slot(
    queue: ModerationQueue,
    state: StateData,
    settings: Settings,
    now: datetime,
    *,
    exclude_id: str | None = None,
) -> datetime:
    return next_slot(
        now,
        state,
        schedule_config(settings),
        _scheduled_moments(queue, now, exclude_id),
    )


def schedule_new(
    queue: ModerationQueue,
    state_store: StateStore,
    settings: Settings,
    now: datetime,
) -> int:
    """Поставить новые посты в ближайшие свободные слоты."""
    state = state_store.load()
    scheduled = 0
    for item in queue.list(status="new"):
        slot = next_free_slot(
            queue,
            state,
            settings,
            now,
            exclude_id=item.candidate.id,
        )
        queue.update(
            item.candidate.id,
            status="scheduled",
            scheduled_at=slot.isoformat(),
            feedback="auto",
        )
        log.info(
            "Запланирован %s на %s", item.candidate.id, slot.isoformat()
        )
        scheduled += 1
    return scheduled


def publish_due(
    queue: ModerationQueue,
    state_store: StateStore,
    publisher: Publisher,
    settings: Settings,
    now: datetime,
    *,
    dry_run: bool = False,
) -> dict[str, list[str]]:
    """Опубликовать всё, чей слот наступил. Ошибки не валят остальные посты."""
    config = schedule_config(settings)
    state = state_store.load()
    result: dict[str, list[str]] = {
        "published": [],
        "would_publish": [],
        "rescheduled": [],
        "deduped": [],
        "errors": [],
    }

    due_items = [
        item for item in queue.list(status="scheduled") if _is_due(item, now)
    ]
    for item in due_items:
        if item.candidate.url in state.published_urls:
            queue.update(
                item.candidate.id,
                status="published",
                feedback="dedup: уже в истории",
            )
            result["deduped"].append(item.candidate.id)
            log.warning(
                "Пропускаю дубль %s: URL уже опубликован",
                item.candidate.id,
            )
            continue
        if dry_run:
            result["would_publish"].append(item.candidate.id)
            log.info("dry-run: опубликовал бы %s", item.candidate.id)
            continue
        try:
            outcome = publisher.publish_post(item, state)
        except Exception as exc:  # noqa: BLE001 - один пост не должен валить цикл
            log.exception("Ошибка публикации %s", item.candidate.id)
            result["errors"].append(f"{item.candidate.id}: {exc}")
            continue

        if outcome.published:
            queue.update(item.candidate.id, status="published")
            result["published"].append(item.candidate.id)
            log.info("Опубликован %s", item.candidate.id)
            continue

        retry_at = now + timedelta(
            minutes=max(1, config.post_interval_minutes)
        )
        new_slot = next_free_slot(
            queue,
            state,
            settings,
            retry_at,
            exclude_id=item.candidate.id,
        )
        queue.update(
            item.candidate.id,
            status="scheduled",
            scheduled_at=new_slot.isoformat(),
            feedback=outcome.reason,
        )
        result["rescheduled"].append(item.candidate.id)
        log.warning(
            "Не опубликован %s (%s), новый слот %s",
            item.candidate.id,
            outcome.reason,
            new_slot.isoformat(),
        )

    state_store.save(state)
    return result


def publish_first(
    queue: ModerationQueue,
    state_store: StateStore,
    publisher: Publisher,
) -> str | None:
    """Опубликовать самый ранний запланированный пост, игнорируя слот."""
    items = [
        item
        for item in queue.list(status="scheduled")
        if item.scheduled_at
    ]
    if not items:
        return None
    state = state_store.load()
    fresh: list[ModerationItem] = []
    for item in items:
        if item.candidate.url in state.published_urls:
            queue.update(
                item.candidate.id,
                status="published",
                feedback="dedup: уже в истории",
            )
            log.warning("Пропускаю дубль %s при publish-now", item.candidate.id)
            continue
        fresh.append(item)
    if not fresh:
        return None
    item = min(fresh, key=lambda queued: queued.scheduled_at)
    publisher.publish_immediately(item, state)
    state_store.save(state)
    queue.update(
        item.candidate.id,
        status="published",
        feedback="publish-now",
    )
    log.info("Опубликован вне слота: %s", item.candidate.id)
    return item.candidate.id


def collect(queue: ModerationQueue, state_store: StateStore) -> dict:
    """Один прогон сборщика с теми же гейтами, что и на ПК."""
    settings = load_settings()
    orchestrator = Orchestrator(
        config=PipelineConfig(
            max_posts=settings.max_posts_per_day,
            state_path=settings.state_path,
        ),
        state_store=state_store,
    )
    sources = load_sources(ROOT / "config" / "sources.yaml")
    scheduler = Scheduler(
        settings=settings,
        orchestrator=orchestrator,
        queue=queue,
        state_store=state_store,
        config=SchedulerConfig(
            interval_minutes=settings.post_interval_minutes,
            collect_hours=list(range(8, 23)),
            max_posts_per_run=settings.max_posts_per_day,
            queue_limit=int(os.environ.get("QUEUE_LIMIT", "20")),
            lock_path=ROOT / "state" / "scheduler.lock",
        ),
        candidate_fetcher=lambda: fetch_candidates(
            sources, per_feed=5, limit=60
        ),
        logger=log,
    )
    result = scheduler.run_cycle()
    summary = {
        "skipped": result.skipped,
        "reason": result.reason,
        "enqueued": result.enqueued,
    }
    if result.pipeline is not None:
        summary["stats"] = result.pipeline.stats
        summary["errors"] = [
            f"{error.stage}/{error.candidate_id}: {error.error}"
            for error in result.pipeline.errors
        ]
    return summary


def ping_healthcheck(url: str, *, failed: bool) -> None:
    if not url:
        return
    try:
        import httpx

        target = url.rstrip("/")
        if failed:
            target += "/fail"
        httpx.get(target, timeout=5.0)
    except Exception:  # noqa: BLE001 - пинг не должен ломать цикл
        log.warning("healthcheck ping failed")


def write_step_summary(payload: dict) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    lines = ["## Gaming News cycle", ""]
    for key, value in payload.items():
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        lines.append(f"- **{key}**: {value}")
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    except OSError:
        pass


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-collect", action="store_true")
    parser.add_argument("--no-publish", action="store_true")
    parser.add_argument(
        "--publish-now",
        action="store_true",
        help="опубликовать самый ранний пост сразу, вне слота",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    env_dry = os.environ.get("CI_DRY_RUN", "").strip().lower()
    dry_run = args.dry_run or env_dry in ("1", "true", "yes", "on")

    if args.publish_now and dry_run:
        log.warning("publish-now принудительно включает live")
        dry_run = False

    settings = load_settings()
    now = datetime.now(ZoneInfo(settings.timezone))
    queue = ModerationQueue(ROOT / "state" / "moderation_queue.json")
    state_store = StateStore(settings.state_path)

    log.info(
        "Цикл: %s; очередь: %s",
        "dry-run" if dry_run else "live",
        queue.counts(),
    )

    payload: dict = {
        "mode": "dry-run" if dry_run else "live",
        "time": now.isoformat(),
        "dry_run": dry_run,
    }
    failed = False

    telegram = None
    if settings.telegram_bot_token and settings.telegram_chat_id:
        telegram = TelegramClient(settings.telegram_bot_token)

    publish_result = None
    if not args.no_publish:
        if dry_run:
            if telegram is not None:
                publish_result = publish_due(
                    queue,
                    state_store,
                    Publisher(
                        settings=settings,
                        telegram=telegram,
                        state_store=state_store,
                    ),
                    settings,
                    now,
                    dry_run=True,
                )
            else:
                log.warning("dry-run без Telegram: пропускаю фазу публикации")
        elif telegram is None:
            log.error("нет TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID")
            failed = True
        else:
            publisher = Publisher(
                settings=settings,
                telegram=telegram,
                state_store=state_store,
            )
            if args.publish_now:
                try:
                    payload["publish_now"] = publish_first(
                        queue, state_store, publisher
                    )
                except Exception as exc:  # noqa: BLE001
                    log.exception("publish-now failed")
                    payload["publish_now_error"] = str(exc)
                    failed = True
            publish_result = publish_due(
                queue, state_store, publisher, settings, now
            )
            if publish_result["errors"]:
                failed = True
        if publish_result is not None:
            payload["publish"] = publish_result

    if not args.no_collect:
        try:
            payload["collect"] = collect(queue, state_store)
        except Exception as exc:  # noqa: BLE001
            log.exception("Ошибка сбора")
            payload["collect_error"] = str(exc)
            failed = True

    try:
        planned = schedule_new(queue, state_store, settings, now)
        payload["scheduled_new"] = planned
    except Exception as exc:  # noqa: BLE001
        log.exception("Ошибка планирования")
        payload["schedule_error"] = str(exc)
        failed = True

    payload["queue"] = queue.counts()
    try:
        payload["usage_today"] = usage_summary(
            settings.usage_path, tz=settings.timezone
        )
    except Exception:  # noqa: BLE001
        pass

    ping_healthcheck(settings.healthcheck_url, failed=failed)
    write_step_summary(payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    if failed:
        log.error("Цикл завершён с ошибками")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
