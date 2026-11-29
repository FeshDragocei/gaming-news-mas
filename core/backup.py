"""Резервные копии state/ с ротацией."""
from __future__ import annotations

import json
import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SKIP_SUFFIXES = (".lock", ".tmp")
SKIP_NAMES = {"shutdown.flag"}


class BackupManager:
    """Копирует state/ в backups/ по расписанию и при остановке."""

    def __init__(
        self,
        *,
        state_dir: Path,
        backup_dir: Path,
        keep: int = 7,
        interval_minutes: int = 60,
        clock: Any | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.state_dir = state_dir
        self.backup_dir = backup_dir
        self.keep = max(1, keep)
        self.interval_minutes = max(1, interval_minutes)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.logger = logger or logging.getLogger("backup")

    def _marker(self) -> Path:
        return self.backup_dir / ".last_backup"

    def _due(self) -> bool:
        marker = self._marker()
        if not marker.exists():
            return True
        try:
            last = datetime.fromisoformat(
                marker.read_text(encoding="utf-8").strip()
            )
        except (OSError, ValueError):
            return True
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        age = self.clock() - last
        return age.total_seconds() >= self.interval_minutes * 60

    def maybe_backup(self, *, force: bool = False) -> Path | None:
        """Делает бэкап, если прошёл интервал или force=True."""
        if not force and not self._due():
            return None
        return self.backup_now()

    def backup_now(self, reason: str = "scheduled") -> Path | None:
        """Создаёт копию state/ и возвращает путь к ней."""
        if not self.state_dir.exists():
            return None
        stamp = self.clock().strftime("%Y%m%d_%H%M%S")
        target = self.backup_dir / f"state_{stamp}"
        suffix = 1
        while target.exists():
            target = self.backup_dir / f"state_{stamp}_{suffix}"
            suffix += 1
        try:
            target.mkdir(parents=True, exist_ok=False)
            copied: list[dict[str, Any]] = []
            for source in sorted(self.state_dir.iterdir()):
                if not source.is_file():
                    continue
                if source.name in SKIP_NAMES:
                    continue
                if source.name.endswith(SKIP_SUFFIXES):
                    continue
                destination = target / source.name
                shutil.copy2(source, destination)
                copied.append(
                    {
                        "name": source.name,
                        "size": destination.stat().st_size,
                    }
                )
            manifest = {
                "created_at": self.clock().isoformat(),
                "reason": reason,
                "source": str(self.state_dir),
                "files": copied,
            }
            (target / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            self._marker().parent.mkdir(parents=True, exist_ok=True)
            self._marker().write_text(
                self.clock().isoformat(), encoding="utf-8"
            )
            self._rotate()
            self.logger.info("Бэкап state: %s (%s файлов)", target, len(copied))
            return target
        except OSError as exc:
            self.logger.warning("Бэкап не удался: %s", exc)
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)
            return None

    def _rotate(self) -> None:
        backups = sorted(
            (
                path
                for path in self.backup_dir.iterdir()
                if path.is_dir() and path.name.startswith("state_")
            ),
            key=lambda path: path.name,
        )
        while len(backups) > self.keep:
            old = backups.pop(0)
            shutil.rmtree(old, ignore_errors=True)
