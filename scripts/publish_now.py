"""Одноразовая публикация поста из очереди (для теста или срочно)."""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from core.config import load_settings  # noqa: E402
from core.publisher import Publisher  # noqa: E402
from core.queue import ModerationQueue  # noqa: E402
from core.schedule import ScheduleConfig  # noqa: E402
from core.state import StateStore  # noqa: E402
from core.telegram import TelegramClient  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--id", default=None, help="candidate id")
    parser.add_argument(
        "--force",
        action="store_true",
        help="игнорировать окно публикации",
    )
    args = parser.parse_args()

    settings = load_settings()
    settings.require_telegram()

    queue = ModerationQueue(ROOT / "state" / "moderation_queue.json")
    if args.id:
        item = queue.get(args.id)
    else:
        candidates = queue.list(status="scheduled")
        if not candidates:
            candidates = queue.list(status="new")
        item = candidates[0] if candidates else None

    if item is None:
        print("Нет подходящего поста в очереди.")
        return

    schedule_config = None
    if args.force:
        schedule_config = ScheduleConfig(
            allowed_hours=list(range(24)),
            min_interval_minutes=0,
            max_posts_per_day=settings.max_posts_per_day,
            post_interval_minutes=0,
        )

    telegram = TelegramClient(settings.telegram_bot_token)
    publisher = Publisher(
        settings=settings,
        telegram=telegram,
        state_store=StateStore(settings.state_path),
        schedule_config=schedule_config,
    )

    outcome = publisher.publish_post(item)
    if not outcome.published:
        print(f"Не опубликовано: {outcome.reason}")
        return

    queue.update(item.candidate.id, status="published")
    print(f"Опубликовано: {item.draft.headline}")
    print(f"message_id={outcome.post.message_id}")
    telegram.send_message(
        settings.telegram_moderator_chat_id,
        f"Опубликовано (тест): {item.draft.headline}",
    )


if __name__ == "__main__":
    main()
