"""Ручной бэкап state."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.backup import BackupManager  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", type=int, default=7)
    parser.add_argument("--interval", type=int, default=60)
    args = parser.parse_args()

    manager = BackupManager(
        state_dir=ROOT / "state",
        backup_dir=ROOT / "backups",
        keep=args.keep,
        interval_minutes=args.interval,
    )
    target = manager.backup_now(reason="manual")
    if target is None:
        print("Бэкап не создан (см. logs)")
        raise SystemExit(1)
    print(target)


if __name__ == "__main__":
    main()
