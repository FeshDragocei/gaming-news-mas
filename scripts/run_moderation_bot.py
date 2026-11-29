"""Постоянный бот модерации."""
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
from core.moderation import ModerationBot  # noqa: E402
from core.publisher import Publisher  # noqa: E402
from core.queue import ModerationQueue  # noqa: E402
from core.shutdown import (  # noqa: E402
    ShutdownFlag,
    install_signal_handlers,
)
from core.state import StateStore  # noqa: E402
from core.telegram import TelegramClient  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--once",
        action="store_true",
        help="обработать текущую пачку updates и выйти",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="не публиковать в канал",
    )
    parser.add_argument(
        "--auto",
        action="store_true",
        help="публиковать без аппрува",
    )
    parser.add_argument("--poll-seconds", type=int, default=25)
    parser.add_argument("--max-human-rewrites", type=int, default=2)
    parser.add_argument(
        "--ignore-schedule",
        action="store_true",
        help="игнорировать окна и интервалы (для теста)",
    )
    parser.add_argument(
        "--post-interval",
        type=int,
        default=None,
        help="интервал между постами в минутах",
    )
    args = parser.parse_args()

    (ROOT / "logs").mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        RotatingFileHandler(
            ROOT / "logs" / "moderation.log",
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
    logger = logging.getLogger("moderation")

    settings = load_settings()
    settings.require_telegram()

    update: dict = {}
    if args.post_interval is not None:
        update["post_interval_minutes"] = args.post_interval
    if args.ignore_schedule:
        update.update(
            {
                "allowed_hours": list(range(24)),
                "min_interval_minutes": 0,
                "post_interval_minutes": (
                    args.post_interval
                    if args.post_interval is not None
                    else 0
                ),
            }
        )
    if update:
        settings = settings.model_copy(update=update)

    auto_publish = args.auto or settings.auto_publish
    logger.info(
        "Режим: %s",
        "авто" if auto_publish else "ручной",
    )

    state_store = StateStore(settings.state_path)
    queue = ModerationQueue(ROOT / "state" / "moderation_queue.json")
    telegram = TelegramClient(settings.telegram_bot_token)
    publisher = Publisher(
        settings=settings,
        telegram=telegram,
        state_store=state_store,
        max_human_rewrites=args.max_human_rewrites,
    )
    alerts = AlertManager(
        name="moderation",
        telegram=telegram,
        chat_id=settings.alert_chat_id
        or settings.telegram_moderator_chat_id,
        state_path=ROOT / "state" / "alerts_moderation.json",
        threshold=settings.alert_threshold,
        cooldown_minutes=settings.alert_cooldown_minutes,
        logger=logger,
    )
    heartbeat = Heartbeat(
        path=ROOT / "state" / "heartbeat_moderation.json",
        component="moderation",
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

    bot = ModerationBot(
        settings=settings,
        telegram=telegram,
        queue=queue,
        publisher=publisher,
        state_store=state_store,
        offset_path=ROOT / "state" / "moderation_offset.json",
        poll_seconds=args.poll_seconds,
        max_human_rewrites=args.max_human_rewrites,
        dry_run=args.dry_run,
        auto_publish=auto_publish,
        logger=logger,
        alerts=alerts,
        heartbeat=heartbeat,
        backup=backup,
        shutdown=shutdown,
        usage_path=settings.usage_path,
    )

    if args.once:
        try:
            processed = bot.process_once()
            print(f"Обработано updates: {processed}")
            print(f"Очередь: {queue.counts()}")
        finally:
            heartbeat.beat("stopped")
        return

    bot.run_forever()


if __name__ == "__main__":
    main()
