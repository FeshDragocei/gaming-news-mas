"""Отчёт по расходам на модели."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.usage import prune, summary  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tz", default="Europe/Moscow")
    parser.add_argument("--prune-days", type=int, default=0)
    args = parser.parse_args()

    path = ROOT / "state" / "usage.jsonl"
    if args.prune_days > 0:
        removed = prune(path, days=args.prune_days)
        print(f"Удалено записей: {removed}")
    report = summary(path, tz=args.tz)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
