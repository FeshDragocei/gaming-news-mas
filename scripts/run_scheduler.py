"""Запуск планировщика сбора новостей."""
import argparse
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from core.alerts import AlertManager  # noqa: E402
from core.backup import BackupManager  # noqa: E402
from core.config import load_settings  # noqa: E402
from core.health import Heartbeat  # noqa: E402
from core.orchestrator import Orchestrator, PipelineConfig  # noqa: E402
from core.queue import ModerationQueue  # noqa: E402
from core.rss import fetch_candidates, load_sources  # noqa: E402
from core.scheduler import Scheduler, SchedulerConfig  # noqa: E402
from core.shutdown import (  # noqa: E402
    ShutdownFlag,
    install_signal_handlers,
)
from core.state import StateStore  # noqa: E402
from core.telegram import TelegramClient  # noqa: E402
from core.usage import summary as usage_summary  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--once",
        action="store_true",
        help="выполнить один цикл и выйти",
    )
    parser.add_argument("--interval", type=int, default=30)
    parser.add_argument("--max-posts", type=int, default=10)
    parser.add_argument(
        "--ignore-schedule",
        action="store_true",
        help="игнорировать окно сбора (для теста)",
    )
    args = parser.parse_args()

    (ROOT / "logs").mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        RotatingFileHandler(
            ROOT / "logs" / "scheduler.log",
            maxBytes=5_000_000,
            backupCount=3,
            encoding="utf-8",
        )
    ]
    if sys.stdout is not None:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=handlers,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logger = logging.getLogger("scheduler")

    settings = load_settings()
    state_store = StateStore(settings.state_path)
    orchestrator = Orchestrator(
        config=PipelineConfig(
            max_posts=args.max_posts,
            state_path=settings.state_path,
        ),
        state_store=state_store,
    )
    queue = ModerationQueue(ROOT / "state" / "moderation_queue.json")

    sources = load_sources(ROOT / "config" / "sources.yaml")

    def fetch_candidates_for_run():
        return fetch_candidates(sources, per_feed=5, limit=60)

    telegram = None
    if settings.telegram_bot_token:
        telegram = TelegramClient(settings.telegram_bot_token)

    alerts = AlertManager(
        name="scheduler",
        telegram=telegram,
        chat_id=settings.alert_chat_id
        or settings.telegram_moderator_chat_id,
        state_path=ROOT / "state" / "alerts_scheduler.json",
        threshold=settings.alert_threshold,
        cooldown_minutes=settings.alert_cooldown_minutes,
        logger=logger,
    )
    heartbeat = Heartbeat(
        path=ROOT / "state" / "heartbeat_scheduler.json",
        component="scheduler",
        healthcheck_url=settings.healthcheck_url,
    )
    backup = BackupManager(
        state_dir=ROOT / "state",
        backup_dir=settings.backup_dir,
        interval_minutes=settings.backup_interval_minutes,
        logger=logger,
    )
    shutdown = ShutdownFlag()
    shutdown.clear()
    install_signal_handlers(shutdown, logger=logger)

    scheduler_config = SchedulerConfig(
        interval_minutes=args.interval,
        collect_hours=(
            list(range(24))
            if args.ignore_schedule
            else list(range(8, 23))
        ),
        max_posts_per_run=args.max_posts,
        lock_path=ROOT / "state" / "scheduler.lock",
    )
    scheduler = Scheduler(
        settings=settings,
        orchestrator=orchestrator,
        queue=queue,
        state_store=state_store,
        config=scheduler_config,
        candidate_fetcher=fetch_candidates_for_run,
        logger=logger,
        alerts=alerts,
        heartbeat=heartbeat,
        backup=backup,
        shutdown=shutdown,
        usage_path=settings.usage_path,
    )

    if args.once:
        try:
            result = scheduler.run_cycle()
            print(
                f"skipped={result.skipped} "
                f"reason={result.reason!r} "
                f"enqueued={result.enqueued}"
            )
            if result.pipeline:
                print(f"stats={result.pipeline.stats}")
                for error in result.pipeline.errors:
                    print(
                        f"ERROR [{error.stage}] "
                        f"{error.candidate_id}: {error.error}"
                    )
            print(f"usage={usage_summary(settings.usage_path, tz=settings.timezone)}")
        finally:
            heartbeat.beat("stopped")
        return

    scheduler.run_forever()


if __name__ == "__main__":
    main()
