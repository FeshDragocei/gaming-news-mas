"""Тесты очереди модерации."""
from datetime import datetime, timezone

from core.images import ImageResult
from core.queue import ModerationItem, ModerationQueue
from harness.curator_schema import Candidate
from harness.editor_schema import EditorOutput
from harness.writer_schema import WriterOutput

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)


def make_item(
    item_id: str = "test",
    status: str = "new",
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
    )


def test_add_and_get(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    assert queue.add(make_item()) is True

    item = queue.get("test")
    assert item is not None
    assert item.status == "new"
    assert item.candidate.id == "test"


def test_duplicate_add_is_ignored(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(make_item())
    assert queue.add(make_item()) is False
    assert len(queue.list()) == 1


def test_readd_after_published_replaces(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(make_item())
    queue.update("test", status="published")

    assert queue.add(make_item()) is True
    item = queue.get("test")
    assert item.status == "new"
    assert len(queue.list()) == 1


def test_update_status_and_preview(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(make_item())

    updated = queue.update(
        "test",
        status="published",
        preview_message_id=42,
    )

    assert updated is not None
    assert updated.status == "published"
    assert queue.get("test").preview_message_id == 42


def test_list_by_status(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(make_item("a", "new"))
    queue.add(make_item("b", "preview_sent"))

    assert [item.candidate.id for item in queue.list(status="new")] == ["a"]


def test_remove(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(make_item())

    assert queue.remove("test") is True
    assert queue.get("test") is None
    assert queue.remove("test") is False


def test_counts(tmp_path):
    queue = ModerationQueue(tmp_path / "queue.json")
    queue.add(make_item("a", "new"))
    queue.add(make_item("b", "new"))
    queue.add(make_item("c", "published"))

    assert queue.counts() == {"new": 2, "published": 1}


def test_persists_across_instances(tmp_path):
    path = tmp_path / "queue.json"
    first = ModerationQueue(path)
    first.add(make_item("a", "new"))

    second = ModerationQueue(path)
    assert second.get("a") is not None
