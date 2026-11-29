"""Состояние пайплайна между запусками."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pydantic import BaseModel, Field

from harness.curator_schema import Candidate


class RejectedEntry(BaseModel):
    url: str
    rejected_at: str
    reason: str = ""


class PublishedEntry(BaseModel):
    url: str
    published_at: str


class BacklogEntry(BaseModel):
    candidate: Candidate
    added_at: str


class StateData(BaseModel):
    published_urls: list[str] = Field(default_factory=list)
    published: list[PublishedEntry] = Field(default_factory=list)
    approved_urls: list[str] = Field(default_factory=list)
    rejected: list[RejectedEntry] = Field(default_factory=list)
    backlog: list[BacklogEntry] = Field(default_factory=list)


class StateStore:
    """Читает и пишет state/pipeline_state.json."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> StateData:
        if not self.path.exists():
            return StateData()
        try:
            return StateData.model_validate_json(
                self.path.read_text(encoding="utf-8")
            )
        except Exception:
            return StateData()

    def save(self, state: StateData) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            state.model_dump_json(indent=2),
            encoding="utf-8",
        )


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _within_ttl(iso: str, now: datetime, ttl_hours: int) -> bool:
    try:
        moment = datetime.fromisoformat(iso)
    except ValueError:
        return False
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return now - moment <= timedelta(hours=ttl_hours)


def prune_state(
    state: StateData,
    *,
    now: datetime,
    rejected_ttl_hours: int,
    backlog_ttl_hours: int,
) -> StateData:
    """Убирает устаревшие записи, чтобы state не рос бесконечно."""
    state.rejected = [
        entry
        for entry in state.rejected
        if _within_ttl(entry.rejected_at, now, rejected_ttl_hours)
    ]
    state.backlog = [
        entry
        for entry in state.backlog
        if _within_ttl(entry.added_at, now, backlog_ttl_hours)
    ]
    return state


def filter_seen(
    candidates: list[Candidate],
    state: StateData,
) -> list[Candidate]:
    """Убирает опубликованные, ожидающие модерации и недавно отклонённые."""
    seen = set(state.published_urls)
    seen.update(state.approved_urls)
    seen.update(entry.url for entry in state.rejected)
    return [candidate for candidate in candidates if candidate.url not in seen]


def merge_backlog(
    candidates: list[Candidate],
    state: StateData,
) -> list[Candidate]:
    """Добавляет к новым кандидатам сохранённый backlog."""
    existing = {candidate.url for candidate in candidates}
    merged = list(candidates)
    for entry in state.backlog:
        if entry.candidate.url not in existing:
            merged.append(entry.candidate)
            existing.add(entry.candidate.url)
    return merged


def record_approved(state: StateData, urls: list[str]) -> None:
    """Editor одобрил, но публикация ещё ждёт человека."""
    for url in urls:
        if url not in state.published_urls and url not in state.approved_urls:
            state.approved_urls.append(url)


def record_published(
    state: StateData,
    urls: list[str],
    now: datetime | None = None,
) -> None:
    moment = (now or utc_now()).isoformat()
    known = {entry.url for entry in state.published}
    for url in urls:
        if url in state.approved_urls:
            state.approved_urls.remove(url)
        if url not in state.published_urls:
            state.published_urls.append(url)
        if url not in known:
            state.published.append(
                PublishedEntry(url=url, published_at=moment)
            )
            known.add(url)


def record_rejected(
    state: StateData,
    urls: list[str],
    reason: str,
    now: datetime,
) -> None:
    existing = {entry.url for entry in state.rejected}
    for url in urls:
        if url in state.published_urls:
            continue
        if url in state.approved_urls:
            state.approved_urls.remove(url)
        if url not in existing:
            state.rejected.append(
                RejectedEntry(
                    url=url,
                    rejected_at=now.isoformat(),
                    reason=reason,
                )
            )
            existing.add(url)


def set_backlog(
    state: StateData,
    candidates: list[Candidate],
    now: datetime,
) -> None:
    state.backlog = [
        BacklogEntry(candidate=candidate, added_at=now.isoformat())
        for candidate in candidates
    ]
