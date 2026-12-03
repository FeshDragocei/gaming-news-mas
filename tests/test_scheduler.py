"""Тесты планировщика."""
import os
import time
from datetime import datetime, timezone

from core.config import Settings
from core.images import ImageResult
from core.orchestrator import ApprovedPost, PipelineResult
from core.scheduler import FileLock, Scheduler, SchedulerConfig
from core.state import PublishedEntry, StateData, StateStore
from harness.curator_schema import Candidate
from harness.editor_schema import EditorOutput
from harness.writer_schema import WriterOutput

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)


def make_settings() -> Settings:
    return Settings(
        telegram_bot_token="token",
        telegram_chat_id="channel",
        telegram_moderator_chat_id="moderator",
        timezone="UTC",
    )


def make_candidate() -> Candidate:
    return Candidate(
        id="test",
        title="Новость",
        source="Test",
        url="https://example.com/test",
        published_at=NOW.isoformat(),
    )


def make_post() -> ApprovedPost:
    return ApprovedPost(
        candidate=make_candidate(),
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
    )


class FakeOrchestrator:
    def __init__(self, approved: int = 1) -> None:
        self.approved = approved
        self.calls = 0
        self.max_posts: list[int | None] = []

    def run(self, candidates, max_posts=None):
        self.calls += 1
        self.max_posts.append(max_posts)
        posts = [make_post()] if self.approved else []
        return PipelineResult(
            run_id="test",
            approved=posts,
            stats={"approved": len(posts)},
        )


class FakeQueue:
    def __init__(self) -> None:
        self.items = []

    def add_many(self, items):
        self.items.extend(items)
        return len(items)

    def list(self, status=None):
        if status is None:
            return list(self.items)
        return [item for item in self.items if item.status == status]


def build_scheduler(
    tmp_path,
    *,
    orchestrator: FakeOrchestrator,
    queue: FakeQueue,
    collect_hours=None,
    clock=None,
    fetcher=None,
    queue_limit=None,
) -> Scheduler:
    return Scheduler(
        settings=make_settings(),
        orchestrator=orchestrator,
        queue=queue,
        state_store=StateStore(
            tmp_path / "pipeline_state.json"
        ),
        config=SchedulerConfig(
            interval_minutes=1,
            collect_hours=collect_hours or list(range(8, 23)),
            lock_path=tmp_path / "scheduler.lock",
            queue_limit=queue_limit,
        ),
        candidate_fetcher=fetcher or (lambda: [make_candidate()]),
        clock=clock or (lambda: NOW),
        sleep=lambda seconds: None,
    )


def test_file_lock_acquire_and_release(tmp_path):
    lock = FileLock(tmp_path / "scheduler.lock")
    assert lock.acquire() is True
    assert lock.acquire() is False
    lock.release()
    assert lock.acquire() is True
    lock.release()


def test_file_lock_takes_over_stale(tmp_path):
    path = tmp_path / "scheduler.lock"
    path.write_text("old", encoding="utf-8")
    old = time.time() - 3 * 3600
    os.utime(path, (old, old))

    lock = FileLock(path, stale_after_minutes=60)
    assert lock.acquire() is True
    lock.release()


def test_run_once_skips_outside_collect_hours(tmp_path):
    orchestrator = FakeOrchestrator()
    queue = FakeQueue()
    scheduler = build_scheduler(
        tmp_path,
        orchestrator=orchestrator,
        queue=queue,
        collect_hours=[8, 9, 10],
        clock=lambda: datetime(
            2026, 11, 22, 3, 0, tzinfo=timezone.utc
        ),
    )

    result = scheduler.run_once()

    assert result.skipped is True
    assert "outside collect hours" in result.reason
    assert orchestrator.calls == 0
    assert queue.items == []


def test_run_once_enqueues_approved(tmp_path):
    orchestrator = FakeOrchestrator(approved=1)
    queue = FakeQueue()
    scheduler = build_scheduler(
        tmp_path,
        orchestrator=orchestrator,
        queue=queue,
        collect_hours=[12],
    )

    result = scheduler.run_once()

    assert result.skipped is False
    assert result.pipeline is not None
    assert len(result.pipeline.approved) == 1
    assert result.enqueued == 1
    assert len(queue.items) == 1
    assert queue.items[0].candidate.id == "test"


def test_run_once_skips_queue_without_approved(tmp_path):
    orchestrator = FakeOrchestrator(approved=0)
    queue = FakeQueue()
    scheduler = build_scheduler(
        tmp_path,
        orchestrator=orchestrator,
        queue=queue,
        collect_hours=[12],
    )

    result = scheduler.run_once()

    assert result.pipeline is not None
    assert result.pipeline.approved == []
    assert result.enqueued == 0
    assert queue.items == []


def test_run_once_can_ignore_collect_hours(tmp_path):
    orchestrator = FakeOrchestrator(approved=1)
    queue = FakeQueue()
    scheduler = build_scheduler(
        tmp_path,
        orchestrator=orchestrator,
        queue=queue,
        collect_hours=list(range(24)),
        clock=lambda: datetime(
            2026, 11, 22, 3, 0, tzinfo=timezone.utc
        ),
    )

    result = scheduler.run_once()

    assert result.skipped is False
    assert orchestrator.calls == 1
    assert result.enqueued == 1


def test_run_once_skips_when_daily_cap_reached(tmp_path):
    state = StateData()
    for index in range(10):
        state.published.append(
            PublishedEntry(
                url=f"https://example.com/{index}",
                published_at=NOW.isoformat(),
            )
        )
    StateStore(tmp_path / "pipeline_state.json").save(state)

    orchestrator = FakeOrchestrator()
    queue = FakeQueue()
    scheduler = build_scheduler(
        tmp_path,
        orchestrator=orchestrator,
        queue=queue,
        collect_hours=[12],
    )

    result = scheduler.run_once()

    assert result.skipped is True
    assert "daily cap" in result.reason
    assert orchestrator.calls == 0
    assert queue.items == []


def test_run_once_skips_when_queue_full(tmp_path):
    from types import SimpleNamespace

    orchestrator = FakeOrchestrator()
    queue = FakeQueue()
    queue.items = [
        SimpleNamespace(
            status="scheduled",
            scheduled_at=NOW.isoformat(),
        )
        for _ in range(10)
    ]
    scheduler = build_scheduler(
        tmp_path,
        orchestrator=orchestrator,
        queue=queue,
        collect_hours=[12],
    )

    result = scheduler.run_once()

    assert result.skipped is True
    assert "queue full" in result.reason
    assert orchestrator.calls == 0


def test_run_once_respects_custom_queue_limit(tmp_path):
    from types import SimpleNamespace

    orchestrator = FakeOrchestrator()
    queue = FakeQueue()
    queue.items = [
        SimpleNamespace(
            status="scheduled",
            scheduled_at="2026-11-23T09:00:00+03:00",
        )
        for _ in range(12)
    ]
    scheduler = build_scheduler(
        tmp_path,
        orchestrator=orchestrator,
        queue=queue,
        collect_hours=[12],
        queue_limit=20,
    )

    result = scheduler.run_once()

    assert result.skipped is False
    assert "queue full" not in result.reason
    assert orchestrator.calls == 1


class FakeHeartbeat:
    def __init__(self) -> None:
        self.beats: list[tuple[str, dict]] = []

    def beat(self, status: str = "ok", **extra) -> None:
        self.beats.append((status, extra))


class StopAfter:
    def __init__(self, calls: int = 2) -> None:
        self.calls = 0
        self.limit = calls

    def is_set(self) -> bool:
        self.calls += 1
        return self.calls > self.limit


def test_sleep_writes_heartbeat_while_waiting(tmp_path):
    """Во время 30-минутного ожидания heartbeat не должен устаревать."""
    heartbeat = FakeHeartbeat()
    scheduler = Scheduler(
        settings=make_settings(),
        orchestrator=FakeOrchestrator(),
        queue=FakeQueue(),
        state_store=StateStore(tmp_path / "pipeline_state.json"),
        config=SchedulerConfig(
            interval_minutes=30,
            collect_hours=list(range(8, 23)),
            lock_path=tmp_path / "scheduler.lock",
        ),
        candidate_fetcher=lambda: [],
        sleep=lambda seconds: None,
        heartbeat=heartbeat,
        shutdown=StopAfter(2),
    )

    scheduler._sleep_with_heartbeat(1800)

    assert len(heartbeat.beats) == 2
    assert all(status == "ok" for status, _ in heartbeat.beats)
    assert heartbeat.beats[0][1]["phase"] == "waiting"
