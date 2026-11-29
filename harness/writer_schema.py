"""Схемы данных для Writer."""
from pydantic import BaseModel, Field


class WriterInput(BaseModel):
    """Вход Writer: выбранная новость и полный текст статьи."""

    title: str
    source: str
    url: str
    category: str
    reason: str
    article_text: str
    image_url: str | None = None


class WriterOutput(BaseModel):
    """Выход Writer: заголовок и тело поста без ссылки."""

    headline: str = Field(min_length=5, max_length=200)
    body: str = Field(min_length=100, max_length=2000)
