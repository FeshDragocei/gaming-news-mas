"""Тесты бэкапов state."""
import json
from datetime import datetime, timezone

from core.backup import BackupManager

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def make_manager(tmp_path, **kwargs) -> BackupManager:
    state = tmp_path / "state"
    state.mkdir(exist_ok=True)
    return BackupManager(
        state_dir=state,
        backup_dir=tmp_path / "backups",
        clock=lambda: NOW,
        **kwargs,
    )


def test_backup_copies_files_and_skips_locks(tmp_path):
    manager = make_manager(tmp_path, keep=2)
    (tmp_path / "state" / "pipeline.json").write_text(
        '{"a":1}', encoding="utf-8"
    )
    (tmp_path / "state" / "queue.json").write_text(
        '{"b":2}', encoding="utf-8"
    )
    (tmp_path / "state" / "x.lock").write_text("lock", encoding="utf-8")

    target = manager.backup_now()
    assert target is not None
    assert (target / "pipeline.json").exists()
    assert (target / "queue.json").exists()
    assert not (target / "x.lock").exists()
    manifest = json.loads(
        (target / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["reason"] == "scheduled"


def test_rotate_keeps_requested_count(tmp_path):
    manager = make_manager(tmp_path, keep=2)
    for _ in range(3):
        manager.backup_now()
    dirs = [
        path
        for path in (tmp_path / "backups").iterdir()
        if path.is_dir()
    ]
    assert len(dirs) == 2


def test_maybe_backup_respects_interval(tmp_path):
    manager = make_manager(tmp_path, keep=2, interval_minutes=60)
    first = manager.maybe_backup()
    assert first is not None
    assert manager.maybe_backup() is None
    forced = manager.maybe_backup(force=True)
    assert forced is not None
