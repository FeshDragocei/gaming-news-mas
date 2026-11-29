"""Тесты состояния пайплайна."""
from datetime import datetime, timedelta, timezone

from core.state import (
    BacklogEntry,
    RejectedEntry,
    StateData,
    StateStore,
    filter_seen,
    merge_backlog,
    prune_state,
    record_approved,
    record_published,
    record_rejected,
    set_backlog,
)
from harness.curator_schema import Candidate

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)


def make_candidate(cid: str, url: str) -> Candidate:
    return Candidate(
        id=cid,
        title=f"Новость {cid}",
        source="Test",
        url=url,
        published_at=NOW.isoformat(),
    )


def test_filter_seen_removes_published_and_rejected():
    state = StateData()
    state.published_urls.append("https://a.com/1")
    state.rejected.append(
        RejectedEntry(url="https://a.com/2", rejected_at=NOW.isoformat())
    )
    candidates = [
        make_candidate("1", "https://a.com/1"),
        make_candidate("2", "https://a.com/2"),
        make_candidate("3", "https://a.com/3"),
    ]
    result = filter_seen(candidates, state)
    assert [c.id for c in result] == ["3"]


def test_merge_backlog_appends_missing():
    state = StateData()
    set_backlog(state, [make_candidate("old", "https://a.com/old")], NOW)
    candidates = [make_candidate("new", "https://a.com/new")]
    merged = merge_backlog(candidates, state)
    assert [c.id for c in merged] == ["new", "old"]


def test_merge_backlog_skips_duplicates():
    state = StateData()
    set_backlog(state, [make_candidate("same", "https://a.com/1")], NOW)
    candidates = [make_candidate("same", "https://a.com/1")]
    merged = merge_backlog(candidates, state)
    assert len(merged) == 1


def test_prune_drops_expired_entries():
    state = StateData()
    state.rejected.append(
        RejectedEntry(
            url="https://a.com/old",
            rejected_at=(NOW - timedelta(hours=48)).isoformat(),
        )
    )
    state.backlog.append(
        BacklogEntry(
            candidate=make_candidate("old", "https://a.com/old"),
            added_at=(NOW - timedelta(hours=72)).isoformat(),
        )
    )
    prune_state(
        state,
        now=NOW,
        rejected_ttl_hours=24,
        backlog_ttl_hours=48,
    )
    assert state.rejected == []
    assert state.backlog == []


def test_record_published_is_idempotent():
    state = StateData()
    record_published(state, ["https://a.com/1"], NOW)
    record_published(state, ["https://a.com/1"], NOW)
    assert state.published_urls == ["https://a.com/1"]
    assert len(state.published) == 1


def test_record_approved_then_published_moves():
    state = StateData()
    record_approved(state, ["https://a.com/1"])
    assert state.approved_urls == ["https://a.com/1"]
    assert state.published_urls == []

    record_published(state, ["https://a.com/1"], NOW)
    assert state.approved_urls == []
    assert state.published_urls == ["https://a.com/1"]
    assert state.published[0].published_at == NOW.isoformat()


def test_record_rejected_removes_from_approved():
    state = StateData()
    record_approved(state, ["https://a.com/1"])
    record_rejected(state, ["https://a.com/1"], "skip", NOW)
    assert state.approved_urls == []
    assert len(state.rejected) == 1


def test_record_rejected_skips_published():
    state = StateData()
    record_published(state, ["https://a.com/1"], NOW)
    record_rejected(state, ["https://a.com/1"], "late", NOW)
    assert state.rejected == []


def test_filter_seen_includes_approved():
    state = StateData()
    record_approved(state, ["https://a.com/1"])
    candidates = [
        make_candidate("1", "https://a.com/1"),
        make_candidate("2", "https://a.com/2"),
    ]
    assert [c.id for c in filter_seen(candidates, state)] == ["2"]


def test_record_rejected_is_idempotent():
    state = StateData()
    record_rejected(state, ["https://a.com/1"], "test", NOW)
    record_rejected(state, ["https://a.com/1"], "test", NOW)
    assert len(state.rejected) == 1


def test_state_store_roundtrip(tmp_path):
    store = StateStore(tmp_path / "state.json")
    state = StateData()
    record_published(state, ["https://a.com/1"])
    store.save(state)
    loaded = store.load()
    assert loaded.published_urls == ["https://a.com/1"]


def test_state_store_missing_file_returns_empty(tmp_path):
    store = StateStore(tmp_path / "missing.json")
    assert store.load().published_urls == []
