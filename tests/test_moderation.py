"""Тесты бота модерации."""
import json
import logging
from datetime import datetime, timezone

from core.config import Settings
from core.images import ImageResult
from core.moderation import ModerationBot
from core.publisher import PublishedPost, PublishOutcome
from core.queue import ModerationItem, ModerationQueue
from core.state import StateStore
from harness.curator_schema import Candidate
from harness.editor_schema import EditorOutput
from harness.writer_schema import WriterOutput

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)


def make_settings(tmp_path, **overrides) -> Settings:
    values = {
        "telegram_bot_token": "token",
        "telegram_chat_id": "channel",
        "telegram_moderator_chat_id": "moderator",
        "timezone": "UTC",
        "state_path": tmp_path / "pipeline_state.json",
        "allowed_hours": list(range(24)),
        "min_interval_minutes": 0,
        "max_posts_per_day": 10,
        "post_interval_minutes": 0,
    }
    values.update(overrides)
    return Settings(**values)


def make_item(
    item_id: str = "test",
    status: str = "new",
    preview_message_id: int | None = None,
    human_rewrites: int = 0,
    scheduled_at: str | None = None,
) -> ModerationItem:
    return ModerationItem(
        candidate=Candidate(
            id=item_id,
            title=f"Новость {item_id}",
            source="Test",
            url=f"https://example.com/{item_id}",
            published_at=NOW.isoformat(),
        ),
        draft=WriterOutput(
            headline="Заголовок",
            body="Тело поста. " * 20,
        ),
        image=ImageResult(
            url="https://example.com/image.jpg",
            source="rss",
        ),
        editor_verdict=EditorOutput(verdict="approve"),
        rewrites=0,
        approved_at=NOW.isoformat(),
        category="release",
        reason="test",
        status=status,
        preview_message_id=preview_message_id,
        human_rewrites=human_rewrites,
        scheduled_at=scheduled_at,
    )


class FakeTelegram:
    def __init__(self, updates: list[dict] | None = None) -> None:
        self.updates = list(updates or [])
        self.sent: list[tuple] = []
        self.answered: list[tuple] = []
        self.edited: list[tuple] = []

    def get_updates(self, offset=None, timeout=25, allowed_updates=None):
        batch = self.updates
        self.updates = []
        return batch

    def send_message(
        self,
        chat_id,
        text,
        reply_markup=None,
        parse_mode="HTML",
        disable_web_page_preview=True,
    ):
        self.sent.append((chat_id, text))
        return {"message_id": 1}

    def send_photo(
        self,
        chat_id,
        photo,
        filename,
        caption,
        reply_markup=None,
        parse_mode="HTML",
    ):
        self.sent.append((chat_id, caption))
        return {"message_id": 1}

    def answer_callback_query(self, callback_query_id, text=None):
        self.answered.append((callback_query_id, text))
        return True

    def edit_message_reply_markup(
        self,
        chat_id,
        message_id,
        reply_markup=None,
    ):
        self.edited.append((chat_id, message_id, reply_markup))
        return True


class FakePublisher:
    def __init__(self, publish_result=None) -> None:
        self.preview_calls: list[str] = []
        self.publish_calls: list[str] = []
        self.reject_calls: list[tuple] = []
        self.rewrite_calls: list[tuple] = []
        self.discard_calls: list[str] = []
        self.publish_result = publish_result
        self._next_preview = 600

    def send_preview(self, item):
        self.preview_calls.append(item.candidate.id)
        self._next_preview += 1
        return self._next_preview

    def publish_post(self, item, state=None, media=None, media_ready=False):
        self.publish_calls.append(item.candidate.id)
        if self.publish_result is not None:
            return self.publish_result
        return PublishOutcome(
            published=True,
            post=PublishedPost(
                candidate=item.candidate,
                draft=item.draft,
                message_id=42,
                published_at=NOW.isoformat(),
                image_used=True,
            ),
        )

    def reject_post(self, item, reason):
        self.reject_calls.append((item.candidate.id, reason))

    def rewrite_post(self, item, feedback):
        self.rewrite_calls.append((item.candidate.id, feedback))
        return item.model_copy(
            update={
                "draft": WriterOutput(
                    headline="Новый заголовок",
                    body="Новое тело. " * 20,
                ),
                "editor_verdict": EditorOutput(verdict="approve"),
                "rewrites": item.rewrites + 1,
            }
        )

    def discard_post(self, item):
        self.discard_calls.append(item.candidate.id)


def build_bot(
    tmp_path,
    *,
    telegram: FakeTelegram,
    publisher: FakePublisher,
    queue: ModerationQueue,
    dry_run: bool = False,
    auto_publish: bool = False,
    settings: Settings | None = None,
    clock=None,
) -> ModerationBot:
    settings = settings or make_settings(tmp_path)
    return ModerationBot(
        settings=settings,
        telegram=telegram,
        queue=queue,
        publisher=publisher,
        state_store=StateStore(settings.state_path),
        offset_path=tmp_path / "offset.json",
        poll_seconds=1,
        max_human_rewrites=2,
        dry_run=dry_run,
        auto_publish=auto_publish,
        clock=clock or (lambda: NOW),
        sleep=lambda seconds: None,
        logger=logging.getLogger("test"),
    )


def test_send_new_previews(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(make_item(status="new"))
    telegram = FakeTelegram()
    publisher = FakePublisher()
    bot = build_bot(
        tmp_path, telegram=telegram, publisher=publisher, queue=queue
    )

    sent = bot.send_new_previews()

    assert sent == 1
    item = queue.get("test")
    assert item.status == "preview_sent"
    assert item.preview_message_id == 601


def test_approve_callback_schedules_and_publishes_when_due(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(make_item(status="preview_sent", preview_message_id=501))
    telegram = FakeTelegram(
        [
            {
                "update_id": 1,
                "callback_query": {
                    "id": "q1",
                    "data": "approve:test",
                },
            }
        ]
    )
    publisher = FakePublisher()
    bot = build_bot(
        tmp_path, telegram=telegram, publisher=publisher, queue=queue
    )

    bot.process_once()

    assert publisher.publish_calls == ["test"]
    assert queue.get("test").status == "published"
    assert telegram.answered == [("q1", "Запланировано на 12:00")]
    assert telegram.edited[0][1] == 501


def test_approve_schedules_for_future_slot(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(make_item(status="preview_sent", preview_message_id=501))
    telegram = FakeTelegram(
        [
            {
                "update_id": 1,
                "callback_query": {
                    "id": "q1",
                    "data": "approve:test",
                },
            }
        ]
    )
    publisher = FakePublisher()
    settings = make_settings(
        tmp_path,
        allowed_hours=[9],
        post_interval_minutes=75,
    )
    bot = build_bot(
        tmp_path,
        telegram=telegram,
        publisher=publisher,
        queue=queue,
        settings=settings,
        clock=lambda: datetime(
            2026, 11, 22, 8, 0, tzinfo=timezone.utc
        ),
    )

    bot.process_once()

    item = queue.get("test")
    assert item.status == "scheduled"
    assert item.scheduled_at.startswith("2026-11-22T09:00:00")
    assert publisher.publish_calls == []
    assert telegram.answered == [("q1", "Запланировано на 09:00")]


def test_publish_due_waits_for_future_slot(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(
        make_item(
            status="scheduled",
            scheduled_at="2026-11-22T13:00:00+00:00",
        )
    )
    telegram = FakeTelegram()
    publisher = FakePublisher()
    bot = build_bot(
        tmp_path, telegram=telegram, publisher=publisher, queue=queue
    )

    bot.publish_due()

    assert publisher.publish_calls == []
    assert queue.get("test").status == "scheduled"


def test_publish_due_reschedules_on_block(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(
        make_item(
            status="scheduled",
            scheduled_at=NOW.isoformat(),
        )
    )
    telegram = FakeTelegram()
    publisher = FakePublisher(
        publish_result=PublishOutcome(
            published=False,
            reason="max posts per day reached",
        )
    )
    bot = build_bot(
        tmp_path, telegram=telegram, publisher=publisher, queue=queue
    )

    bot.publish_due()

    item = queue.get("test")
    assert publisher.publish_calls == ["test"]
    assert item.status == "scheduled"
    assert item.scheduled_at != NOW.isoformat()
    assert datetime.fromisoformat(item.scheduled_at) > NOW


def test_skip_callback_rejects(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(make_item(status="preview_sent", preview_message_id=501))
    telegram = FakeTelegram(
        [
            {
                "update_id": 1,
                "callback_query": {
                    "id": "q1",
                    "data": "skip:test",
                },
            }
        ]
    )
    publisher = FakePublisher()
    bot = build_bot(
        tmp_path, telegram=telegram, publisher=publisher, queue=queue
    )

    bot.process_once()

    assert publisher.reject_calls == [("test", "human skip")]
    assert queue.get("test").status == "skipped"


def test_rewrite_reply_creates_new_preview(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(make_item(status="preview_sent", preview_message_id=501))
    telegram = FakeTelegram(
        [
            {
                "update_id": 1,
                "message": {
                    "reply_to_message": {"message_id": 501},
                    "text": "Сделай короче",
                },
            }
        ]
    )
    publisher = FakePublisher()
    bot = build_bot(
        tmp_path, telegram=telegram, publisher=publisher, queue=queue
    )

    bot.process_once()

    assert publisher.rewrite_calls == [("test", "Сделай короче")]
    item = queue.get("test")
    assert item.human_rewrites == 1
    assert item.status == "preview_sent"
    assert item.preview_message_id == 601


def test_unknown_callback_is_answered(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    telegram = FakeTelegram(
        [
            {
                "update_id": 1,
                "callback_query": {
                    "id": "q1",
                    "data": "approve:missing",
                },
            }
        ]
    )
    publisher = FakePublisher()
    bot = build_bot(
        tmp_path, telegram=telegram, publisher=publisher, queue=queue
    )

    bot.process_once()

    assert telegram.answered == [("q1", "Пост не найден")]


def test_offset_is_saved(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    telegram = FakeTelegram(
        [
            {
                "update_id": 7,
                "callback_query": {
                    "id": "q1",
                    "data": "approve:missing",
                },
            }
        ]
    )
    publisher = FakePublisher()
    bot = build_bot(
        tmp_path, telegram=telegram, publisher=publisher, queue=queue
    )

    bot.process_once()

    data = json.loads((tmp_path / "offset.json").read_text())
    assert data["last_update_id"] == 8


def test_dry_run_approve_does_not_publish(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(make_item(status="preview_sent", preview_message_id=501))
    telegram = FakeTelegram(
        [
            {
                "update_id": 1,
                "callback_query": {
                    "id": "q1",
                    "data": "approve:test",
                },
            }
        ]
    )
    publisher = FakePublisher()
    bot = build_bot(
        tmp_path,
        telegram=telegram,
        publisher=publisher,
        queue=queue,
        dry_run=True,
    )

    bot.process_once()

    assert publisher.publish_calls == []
    assert publisher.discard_calls == ["test"]
    item = queue.get("test")
    assert item.status == "published"
    assert item.feedback == "dry-run"
    assert telegram.answered == [("q1", "Запланировано на 12:00")]


def test_rewrite_limit_blocks(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(
        make_item(
            status="preview_sent",
            preview_message_id=501,
            human_rewrites=2,
        )
    )
    telegram = FakeTelegram(
        [
            {
                "update_id": 1,
                "message": {
                    "reply_to_message": {"message_id": 501},
                    "text": "Ещё раз",
                },
            }
        ]
    )
    publisher = FakePublisher()
    bot = build_bot(
        tmp_path, telegram=telegram, publisher=publisher, queue=queue
    )

    bot.process_once()

    assert publisher.rewrite_calls == []
    assert any("Лимит" in text for _, text in telegram.sent)


def test_auto_mode_schedules_without_preview(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(make_item(status="new"))
    telegram = FakeTelegram()
    publisher = FakePublisher()
    bot = build_bot(
        tmp_path,
        telegram=telegram,
        publisher=publisher,
        queue=queue,
        auto_publish=True,
    )

    sent = bot.send_new_previews()

    assert sent == 1
    item = queue.get("test")
    assert item.status == "scheduled"
    assert item.scheduled_at is not None
    assert item.preview_message_id is None
    assert publisher.preview_calls == []
    assert any("Автопубликация" in text for _, text in telegram.sent)


def test_auto_mode_schedules_two_items_with_interval(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(make_item("a", status="new"))
    queue.add(make_item("b", status="new"))
    telegram = FakeTelegram()
    publisher = FakePublisher()
    settings = make_settings(
        tmp_path,
        allowed_hours=list(range(9, 22)),
        post_interval_minutes=75,
    )
    bot = build_bot(
        tmp_path,
        telegram=telegram,
        publisher=publisher,
        queue=queue,
        auto_publish=True,
        settings=settings,
        clock=lambda: datetime(
            2026, 11, 22, 9, 0, tzinfo=timezone.utc
        ),
    )

    bot.send_new_previews()

    first = queue.get("a")
    second = queue.get("b")
    assert first.scheduled_at.startswith("2026-11-22T09:00:00")
    assert second.scheduled_at.startswith("2026-11-22T10:15:00")


def test_auto_mode_publishes_due(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(
        make_item(status="scheduled", scheduled_at=NOW.isoformat())
    )
    telegram = FakeTelegram()
    publisher = FakePublisher()
    bot = build_bot(
        tmp_path,
        telegram=telegram,
        publisher=publisher,
        queue=queue,
        auto_publish=True,
    )

    bot.publish_due()

    assert queue.get("test").status == "published"
    assert publisher.publish_calls == ["test"]


def test_auto_mode_dry_run_does_not_publish(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(
        make_item(status="scheduled", scheduled_at=NOW.isoformat())
    )
    telegram = FakeTelegram()
    publisher = FakePublisher()
    bot = build_bot(
        tmp_path,
        telegram=telegram,
        publisher=publisher,
        queue=queue,
        auto_publish=True,
        dry_run=True,
    )

    bot.publish_due()

    item = queue.get("test")
    assert item.status == "published"
    assert item.feedback == "dry-run"
    assert publisher.publish_calls == []
    assert publisher.discard_calls == ["test"]
