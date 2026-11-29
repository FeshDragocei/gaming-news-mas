"""Файловый лок для процессов."""
from __future__ import annotations

import os
import time
from pathlib import Path


class FileLock:
    """Кроссплатформенный лок через файл с PID."""

    def __init__(self, path: Path, stale_after_minutes: int = 120) -> None:
        self.path = path
        self.stale_after_minutes = stale_after_minutes

    def acquire(self) -> bool:
        if self.path.exists():
            try:
                age = time.time() - self.path.stat().st_mtime
            except FileNotFoundError:
                age = 0
            if age < self.stale_after_minutes * 60:
                return False
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass

        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(
                self.path,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
            )
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            return False

    def touch(self) -> None:
        """Обновить mtime, чтобы долгоживущий процесс не считался устаревшим."""
        try:
            os.utime(self.path, None)
        except FileNotFoundError:
            pass

    def release(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
