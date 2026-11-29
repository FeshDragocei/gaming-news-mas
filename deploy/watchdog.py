"""Watchdog: держит планировщик и бота модерации запущенными."""
from __future__ import annotations

import logging
import subprocess
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.lock import FileLock  # noqa: E402

LOGS = ROOT / "logs"
LOGS.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        RotatingFileHandler(
            LOGS / "watchdog.log",
            maxBytes=5_000_000,
            backupCount=3,
            encoding="utf-8",
        )
    ],
)
logger = logging.getLogger("watchdog")

PYTHONW = ROOT / ".venv" / "Scripts" / "pythonw.exe"
if not PYTHONW.exists():
    PYTHONW = Path(sys.executable)

MODE_FILE = ROOT / "state" / "publish_mode.txt"
SHUTDOWN_FLAG = ROOT / "state" / "shutdown.flag"


def request_shutdown() -> None:
    SHUTDOWN_FLAG.parent.mkdir(parents=True, exist_ok=True)
    SHUTDOWN_FLAG.write_text("watchdog", encoding="utf-8")


def clear_shutdown() -> None:
    try:
        SHUTDOWN_FLAG.unlink()
    except FileNotFoundError:
        pass


def is_live() -> bool:
    try:
        return (
            MODE_FILE.read_text(encoding="utf-8").strip().lower()
            == "live"
        )
    except OSError:
        return False


def build_processes() -> list[tuple[str, list[str]]]:
    scheduler = [
        str(PYTHONW),
        str(ROOT / "scripts" / "run_scheduler.py"),
        "--interval",
        "30",
    ]
    bot = [
        str(PYTHONW),
        str(ROOT / "scripts" / "run_moderation_bot.py"),
        "--auto",
    ]
    if not is_live():
        bot.append("--dry-run")
    health = [
        str(PYTHONW),
        str(ROOT / "scripts" / "health_server.py"),
        "--port",
        "8099",
    ]
    return [
        ("scheduler", scheduler),
        ("moderation", bot),
        ("health", health),
    ]


def spawn(args: list[str]) -> subprocess.Popen:
    flags = 0x08000000 if sys.platform == "win32" else 0
    return subprocess.Popen(
        args,
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
    )


def main() -> None:
    lock = FileLock(ROOT / "state" / "watchdog.lock", stale_after_minutes=2)
    if not lock.acquire():
        logger.warning("Watchdog уже запущен, выхожу")
        return
    clear_shutdown()
    processes = build_processes()
    logger.info(
        "Watchdog started; mode=%s",
        "live" if is_live() else "dry",
    )
    children: dict[str, subprocess.Popen] = {}

    try:
        while True:
            if SHUTDOWN_FLAG.exists():
                logger.info("Shutdown requested, stopping children")
                break
            lock.touch()
            for name, args in processes:
                child = children.get(name)
                if child is None or child.poll() is not None:
                    if child is not None:
                        logger.warning(
                            "%s exited with %s; restarting",
                            name,
                            child.returncode,
                        )
                    children[name] = spawn(args)
                    logger.info(
                        "%s started pid=%s",
                        name,
                        children[name].pid,
                    )
            time.sleep(10)
    except KeyboardInterrupt:
        logger.info("Watchdog stopped")
    finally:
        request_shutdown()
        deadline = time.time() + 30
        while time.time() < deadline:
            alive = [
                name
                for name, child in children.items()
                if child.poll() is None
            ]
            if not alive:
                break
            time.sleep(1)
        for name, child in children.items():
            if child.poll() is None:
                child.terminate()
                logger.info("%s terminated", name)
        lock.release()


if __name__ == "__main__":
    main()
