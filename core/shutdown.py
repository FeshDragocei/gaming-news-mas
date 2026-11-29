"""Graceful shutdown через файл-флаг и сигналы."""
from __future__ import annotations

import json
import logging
import os
import signal
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_FLAG = ROOT_DIR / "state" / "shutdown.flag"

#: Переменная окружения для отдельного флага на процесс. Нужна на VPS:
#: systemd останавливает сервисы по одному, и общий флаг заставил бы
#: соседний сервис тоже завершиться.
FLAG_ENV = "SHUTDOWN_FLAG"


def default_flag_path() -> Path:
    """Путь к флагу остановки с учётом SHUTDOWN_FLAG."""
    override = os.environ.get(FLAG_ENV, "").strip()
    if not override:
        return DEFAULT_FLAG
    path = Path(override).expanduser()
    return path if path.is_absolute() else ROOT_DIR / path


class ShutdownFlag:
    """Файл-флаг: просит все процессы завершиться корректно."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_flag_path()

    def request(self, reason: str = "manual") -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "requested_at": datetime.now(timezone.utc).isoformat(),
            "reason": reason,
        }
        self.path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def clear(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass

    def is_set(self) -> bool:
        return self.path.exists()

    def reason(self) -> str:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return str(raw.get("reason", "unknown"))
        except (OSError, json.JSONDecodeError):
            return "unknown"


def install_signal_handlers(
    flag: ShutdownFlag,
    *,
    logger: logging.Logger | None = None,
) -> None:
    """По SIGINT/SIGTERM просит процессы завершиться, а не падать."""
    log = logger or logging.getLogger("shutdown")

    def _handler(signum: int, _frame: Any) -> None:
        log.info("Получен сигнал %s, запрашиваю остановку", signum)
        flag.request(f"signal {signum}")

    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            signal.signal(sig, _handler)
        except (ValueError, OSError):
            continue
