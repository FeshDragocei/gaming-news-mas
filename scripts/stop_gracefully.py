"""Просит процессы завершиться корректно.

Windows/watchdog: по умолчанию пишет общий флаг state/shutdown.flag.
VPS/systemd: у сервисов отдельные флаги, поэтому используй
    python scripts/stop_gracefully.py --component all
(но правильнее — sudo systemctl stop gaming-news-bot ...).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.shutdown import ShutdownFlag  # noqa: E402

FLAGS = {
    "default": "state/shutdown.flag",
    "scheduler": "state/shutdown_scheduler.flag",
    "moderation": "state/shutdown_moderation.flag",
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--component",
        choices=["all", "default", "scheduler", "moderation"],
        default="default",
        help="какой флаг поставить (по умолчанию общий, для Windows)",
    )
    args = parser.parse_args()

    names = (
        ["default", "scheduler", "moderation"]
        if args.component == "all"
        else [args.component]
    )
    for name in names:
        ShutdownFlag(ROOT / FLAGS[name]).request("manual stop")
        print(f"Флаг остановки: {FLAGS[name]}")
    print("Процессы завершатся в течение ~30 секунд.")


if __name__ == "__main__":
    main()
