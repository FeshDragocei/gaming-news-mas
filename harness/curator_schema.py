"""Схемы данных для Curator."""
from typing import Literal

from pydantic import BaseModel, Field

Category = Literal[
    "release",
    "delay",
    "cancellation",
    "business",
    "hardware",
    "esports",
    "update",
    "rumor",
    "other",
]
Status = Literal["confirmed", "rumor"]


class Candidate(BaseModel):
    """Кандидат на публикацию, собранный Hunter'ом."""

    id: str
    title: str
    source: str
    url: str
    published_at: str
    snippet: str = ""
    image_url: str | None = None


class SelectedStory(BaseModel):
    """Выбранная новость.

    Curator возвращает только id, остальные поля оркестратор берёт из Candidate.
    Так модель не может выдумать URL или заголовок.
    """

    candidate_id: str
    rank: int = Field(ge=1)
    category: Category
    status: Status
    reason: str = Field(min_length=10, max_length=400)


class CuratorOutput(BaseModel):
    """Результат работы Curator."""

    selected: list[SelectedStory] = Field(default_factory=list)
    backlog: list[str] = Field(default_factory=list)
