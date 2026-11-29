"""Живой тест Publisher: превью в чат модератора и кнопки.

По умолчанию работает в demo-режиме и не публикует в канал.
Для реальной публикации после аппрува добавьте --publish.
"""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from core.config import load_settings  # noqa: E402
from core.images import ImageResult  # noqa: E402
from core.orchestrator import ApprovedPost, Orchestrator, PipelineConfig  # noqa: E402
from core.publisher import Publisher  # noqa: E402
from core.rss import fetch_candidates, load_sources  # noqa: E402
from core.state import StateStore  # noqa: E402
from core.telegram import TelegramClient  # noqa: E402
from harness.curator_schema import Candidate  # noqa: E402
from harness.editor_schema import EditorOutput  # noqa: E402
from harness.writer_schema import WriterOutput  # noqa: E402


def demo_post() -> ApprovedPost:
    now = datetime.now(timezone.utc)
    url = (
        "https://www.gamesindustry.biz/"
        "gta-6-was-the-biggest-launch-in-playstation-history-"
        "with-the-highest-number-of-concurrent-players-ever"
    )
    image_url = (
        "https://assetsio.gnwcdn.com/gta-6-drinks.webp"
        "?width=690&quality=85&format=jpg&auto=webp"
    )
    candidate = Candidate(
        id="demo",
        title="Demo news",
        source="GamesIndustry.biz",
        url=url,
        published_at=now.isoformat(),
        image_url=image_url,
    )
    draft = WriterOutput(
        headline="Тестовый пост для проверки модерации",
        body=(
            "Это тестовый текст. Нажмите «Опубликовать», чтобы проверить "
            "сценарий публикации, «Переписать», чтобы отправить замечания "
            "ответом на это сообщение, или «Пропустить», чтобы отклонить пост. "
            "В demo-режиме пост не уйдёт в канал."
        ),
    )
    return ApprovedPost(
        candidate=candidate,
        draft=draft,
        image=ImageResult(
            url=image_url,
            source="demo",
        ),
        editor_verdict=EditorOutput(verdict="approve"),
        rewrites=0,
        approved_at=now.isoformat(),
        category="release",
        reason="demo",
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--live",
        action="store_true",
        help="сначала прогнать Curator/Writer/Editor на реальных RSS",
    )
    parser.add_argument(
        "--publish",
        action="store_true",
        help="реально публиковать в канал после аппрува",
    )
    parser.add_argument("--max-posts", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument(
        "--ignore-schedule",
        action="store_true",
        help="игнорировать окна публикации (для demo)",
    )
    args = parser.parse_args()

    settings = load_settings()
    settings.require_telegram()
    settings = settings.model_copy(
        update={"approval_timeout_seconds": args.timeout}
    )
    if args.ignore_schedule:
        settings = settings.model_copy(
            update={
                "allowed_hours": list(range(24)),
                "min_interval_minutes": 0,
                "max_posts_per_day": 10,
            }
        )

    state_path = (
        settings.state_path
        if args.live
        else ROOT / "state" / "demo_publisher_state.json"
    )
    state_store = StateStore(state_path)
    posts: list[ApprovedPost]

    if args.live:
        sources = load_sources(ROOT / "config" / "sources.yaml")
        candidates = fetch_candidates(sources, per_feed=5, limit=40)
        print(f"Кандидатов: {len(candidates)}")
        orchestrator = Orchestrator(
            config=PipelineConfig(
                max_posts=args.max_posts,
                state_path=state_path,
            ),
            state_store=state_store,
        )
        pipeline = orchestrator.run(candidates)
        print(f"Одобрено Editor: {len(pipeline.approved)}")
        posts = pipeline.approved
    else:
        posts = [demo_post()]
        print("Demo-режим: используется тестовый пост.")

    if not posts:
        print("Нечего публиковать.")
        return

    telegram = TelegramClient(settings.telegram_bot_token)
    publisher = Publisher(
        settings=settings,
        telegram=telegram,
        state_store=state_store,
    )
    result = publisher.publish(posts, dry_run=not args.publish)

    print(f"\nОпубликовано: {len(result.published)}")
    print(f"Пропущено: {len(result.skipped)}")
    print(f"Ожидает: {len(result.pending)}")
    print(f"Ошибки: {len(result.errors)}")

    for item in result.published:
        print(f"- опубликован: {item.candidate.title} (message_id={item.message_id})")
    for item in result.pending:
        print(f"- ожидает: {item.reason}")
    for item in result.errors:
        print(f"- ошибка: {item.error}")


if __name__ == "__main__":
    main()
