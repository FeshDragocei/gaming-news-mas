"""Тесты одноразового цикла для GitHub Actions."""
from datetime import datetime
from zoneinfo import ZoneInfo

from core.config import Settings
from core.images import ImageResult
from core.publisher import PublishOutcome
from core.queue import ModerationItem, ModerationQueue
from core.scheduler import Scheduler, SchedulerConfig
from core.state import PublishedEntry, StateData, StateStore, record_published
from harness.curator_schema import Candidate
from harness.editor_schema import EditorOutput
from harness.writer_schema import WriterOutput
from scripts import ci_cycle

TZ = ZoneInfo("Europe/Moscow")
NOW = datetime(2026, 11, 27, 10, 5, tzinfo=TZ)


def make_settings() -> Settings:
    return Settings(
        telegram_bot_token="token",
        telegram_chat_id="channel",
        telegram_moderator_chat_id="moderator",
        timezone="Europe/Moscow",
        allowed_hours=list(range(9, 22)),
        min_interval_minutes=15,
        max_posts_per_day=10,
        post_interval_minutes=45,
    )


def make_item(item_id: str, *, status: str, scheduled_at: str | None) -> ModerationItem:
    return ModerationItem(
        candidate=Candidate(
            id=item_id,
            title=f"Новость {item_id}",
            source="Test",
            url=f"https://example.com/{item_id}",
            published_at="2026-11-27T06:00:00+00:00",
        ),
        draft=WriterOutput(headline="Заголовок", body="Тело поста. " * 20),
        image=ImageResult(
            url="https://example.com/image.jpg",
            source="rss",
        ),
        editor_verdict=EditorOutput(verdict="approve"),
        rewrites=0,
        approved_at="2026-11-27T06:00:00+00:00",
        category="general",
        reason="test",
        status=status,
        scheduled_at=scheduled_at,
    )


class FakePublisher:
    def __init__(self, published: bool = True) -> None:
        self.published = published
        self.calls: list[str] = []

    def publish_post(self, post, state=None) -> PublishOutcome:
        self.calls.append(post.candidate.id)
        return PublishOutcome(
            published=self.published,
            reason="" if self.published else "hour outside allowed hours",
        )


def setup_queue(tmp_path, items):
    queue = ModerationQueue(tmp_path / "moderation_queue.json")
    queue.add_many(items)
    return queue, StateStore(tmp_path / "pipeline_state.json")


def test_publish_due_marks_published(tmp_path):
    queue, store = setup_queue(
        tmp_path,
        [make_item("a", status="scheduled", scheduled_at="2026-11-27T10:00:00+03:00")],
    )
    publisher = FakePublisher(published=True)

    result = ci_cycle.publish_due(
        queue, store, publisher, make_settings(), NOW
    )

    assert publisher.calls == ["a"]
    assert result["published"] == ["a"]
    assert queue.get("a").status == "published"


def test_publish_due_ignores_future_slot(tmp_path):
    queue, store = setup_queue(
        tmp_path,
        [make_item("a", status="scheduled", scheduled_at="2026-11-27T11:00:00+03:00")],
    )
    publisher = FakePublisher()

    result = ci_cycle.publish_due(
        queue, store, publisher, make_settings(), NOW
    )

    assert publisher.calls == []
    assert result["published"] == []
    assert queue.get("a").status == "scheduled"


def test_publish_due_dry_run_does_not_touch_state(tmp_path):
    queue, store = setup_queue(
        tmp_path,
        [make_item("a", status="scheduled", scheduled_at="2026-11-27T10:00:00+03:00")],
    )
    publisher = FakePublisher()

    result = ci_cycle.publish_due(
        queue, store, publisher, make_settings(), NOW, dry_run=True
    )

    assert publisher.calls == []
    assert result["would_publish"] == ["a"]
    assert queue.get("a").status == "scheduled"


def test_publish_due_reschedules_on_blocked_slot(tmp_path):
    queue, store = setup_queue(
        tmp_path,
        [make_item("a", status="scheduled", scheduled_at="2026-11-27T10:00:00+03:00")],
    )
    publisher = FakePublisher(published=False)

    result = ci_cycle.publish_due(
        queue, store, publisher, make_settings(), NOW
    )

    item = queue.get("a")
    assert result["rescheduled"] == ["a"]
    assert item.status == "scheduled"
    assert item.feedback == "hour outside allowed hours"
    moment = datetime.fromisoformat(item.scheduled_at)
    assert moment > NOW
    assert moment.hour in range(9, 22)


def test_schedule_new_assigns_free_slot(tmp_path):
    queue, store = setup_queue(
        tmp_path, [make_item("a", status="new", scheduled_at=None)]
    )

    planned = ci_cycle.schedule_new(queue, store, make_settings(), NOW)

    item = queue.get("a")
    assert planned == 1
    assert item.status == "scheduled"
    moment = datetime.fromisoformat(item.scheduled_at)
    assert moment >= NOW
    assert moment.hour in range(9, 22)


def test_schedule_new_keeps_post_interval(tmp_path):
    queue, store = setup_queue(
        tmp_path,
        [
            make_item("a", status="scheduled", scheduled_at="2026-11-27T10:00:00+03:00"),
            make_item("b", status="new", scheduled_at=None),
        ],
    )

    ci_cycle.schedule_new(queue, store, make_settings(), NOW)

    moment = datetime.fromisoformat(queue.get("b").scheduled_at)
    assert moment == datetime(2026, 11, 27, 10, 45, tzinfo=TZ)


def test_publish_due_skips_already_published_url(tmp_path):
    queue, store = setup_queue(
        tmp_path,
        [make_item("a", status="scheduled", scheduled_at="2026-11-27T10:00:00+03:00")],
    )
    state = StateData()
    record_published(
        state,
        ["https://example.com/a"],
        datetime(2026, 11, 27, 7, 0, tzinfo=TZ),
    )
    store.save(state)
    publisher = FakePublisher()

    result = ci_cycle.publish_due(
        queue, store, publisher, make_settings(), NOW
    )

    assert publisher.calls == []
    assert result["deduped"] == ["a"]
    assert queue.get("a").status == "published"


def test_publish_first_skips_published_url(tmp_path):
    queue, store = setup_queue(
        tmp_path,
        [
            make_item("a", status="scheduled", scheduled_at="2026-11-27T10:00:00+03:00"),
            make_item("b", status="scheduled", scheduled_at="2026-11-27T11:00:00+03:00"),
        ],
    )
    state = StateData()
    record_published(
        state,
        ["https://example.com/a"],
        datetime(2026, 11, 27, 7, 0, tzinfo=TZ),
    )
    store.save(state)
    publisher = FakeImmediatePublisher()

    published = ci_cycle.publish_first(queue, store, publisher)

    assert published == "b"
    assert publisher.calls == ["b"]
    assert queue.get("a").status == "published"


class FakeImmediatePublisher:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def publish_immediately(self, post, state=None):
        self.calls.append(post.candidate.id)
        return None


def test_publish_first_takes_earliest_and_skips_rest(tmp_path):
    queue, store = setup_queue(
        tmp_path,
        [
            make_item("b", status="scheduled", scheduled_at="2026-11-27T11:00:00+03:00"),
            make_item("a", status="scheduled", scheduled_at="2026-11-27T10:00:00+03:00"),
        ],
    )
    publisher = FakeImmediatePublisher()

    published = ci_cycle.publish_first(queue, store, publisher)

    assert published == "a"
    assert publisher.calls == ["a"]
    assert queue.get("a").status == "published"
    assert queue.get("b").status == "scheduled"
