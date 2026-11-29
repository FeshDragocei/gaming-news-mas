"""Персистентная очередь модерации."""
from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Literal

from pydantic import Field

from core.lock import FileLock
from core.orchestrator import ApprovedPost
from core.state import utc_now

ModerationStatus = Literal[
    "new",
    "preview_sent",
    "rewrite_requested",
    "scheduled",
    "published",
    "skipped",
]


class ModerationItem(ApprovedPost):
    """Пост, ожидающий решения модератора."""

    status: ModerationStatus = "new"
    preview_message_id: int | None = None
    scheduled_at: str | None = None
    human_rewrites: int = 0
    created_at: str = Field(default_factory=lambda: utc_now().isoformat())
    updated_at: str = Field(default_factory=lambda: utc_now().isoformat())
    feedback: str | None = None


class ModerationQueue:
    """JSON-очередь с файловым локом и атомарной записью."""

    def __init__(
        self,
        path: Path,
        lock_path: Path | None = None,
    ) -> None:
        self.path = path
        self.lock = FileLock(
            lock_path or path.with_suffix(path.suffix + ".lock"),
            stale_after_minutes=2,
        )

    @contextmanager
    def _locked(self) -> Iterator[None]:
        deadline = time.monotonic() + 5
        while not self.lock.acquire():
            if time.monotonic() >= deadline:
                raise TimeoutError(f"queue lock busy: {self.lock.path}")
            time.sleep(0.05)
        try:
            yield
        finally:
            self.lock.release()

    def _read(self) -> list[ModerationItem]:
        if not self.path.exists():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

        items: list[ModerationItem] = []
        for entry in raw:
            try:
                items.append(ModerationItem.model_validate(entry))
            except Exception:  # noqa: BLE001
                continue
        return items

    def _write(self, items: list[ModerationItem]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(
                [item.model_dump(mode="json") for item in items],
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        os.replace(tmp, self.path)

    def add(self, item: ModerationItem) -> bool:
        return self.add_many([item]) == 1

    def add_many(self, items: list[ModerationItem]) -> int:
        with self._locked():
            current = self._read()
            by_id = {
                entry.candidate.id: entry for entry in current
            }
            added = 0
            for item in items:
                existing = by_id.get(item.candidate.id)
                if existing is not None:
                    if existing.status not in ("published", "skipped"):
                        continue
                    current = [
                        entry
                        for entry in current
                        if entry.candidate.id != item.candidate.id
                    ]
                current.append(item)
                by_id[item.candidate.id] = item
                added += 1
            if added:
                self._write(current)
            return added

    def list(self, status: str | None = None) -> list[ModerationItem]:
        with self._locked():
            items = self._read()
        if status is None:
            return items
        return [item for item in items if item.status == status]

    def get(self, item_id: str) -> ModerationItem | None:
        with self._locked():
            for item in self._read():
                if item.candidate.id == item_id:
                    return item
        return None

    def update(self, item_id: str, **fields) -> ModerationItem | None:
        with self._locked():
            items = self._read()
            for index, item in enumerate(items):
                if item.candidate.id == item_id:
                    updated = item.model_copy(
                        update={
                            **fields,
                            "updated_at": utc_now().isoformat(),
                        }
                    )
                    items[index] = updated
                    self._write(items)
                    return updated
        return None

    def remove(self, item_id: str) -> bool:
        with self._locked():
            items = self._read()
            filtered = [
                item
                for item in items
                if item.candidate.id != item_id
            ]
            if len(filtered) == len(items):
                return False
            self._write(filtered)
            return True

    def counts(self) -> dict[str, int]:
        with self._locked():
            items = self._read()
        counts: dict[str, int] = {}
        for item in items:
            counts[item.status] = counts.get(item.status, 0) + 1
        return counts
